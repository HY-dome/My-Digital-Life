"""MHR Runtime 主体与密钥登记服务。

本模块负责数据库侧主体/密钥版本生命周期；不提供 HTTP 路由，不消费 nonce，
也不将 Runtime 身份提升为用户、审核员或动作执行主体。
"""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import (
    BodyRigRecord,
    LifeRecord,
    MhrRuntimeKeyRecord,
    MhrRuntimeNonceRecord,
    MhrRuntimeAuditEventRecord,
    MhrRuntimePrincipalRecord,
    SimulationSessionRecord,
)


_ALLOWED_SCOPES = frozenset({"pose_frame:write"})
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class MhrRuntimePrincipalError(ValueError):
    """Runtime 主体或密钥生命周期操作不满足安全约束。"""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _validate_identifier(value: str, label: str) -> None:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise MhrRuntimePrincipalError(f"{label} 格式不合法")


def _validate_future_expiry(expires_at: datetime | None, now: datetime) -> None:
    if expires_at is not None and _utc(expires_at) <= now:
        raise MhrRuntimePrincipalError("有效期必须晚于当前时间")


def _validate_audit_actor(actor_type: str, actor_id: str) -> None:
    if actor_type not in {"admin_operator", "system_provisioner"}:
        raise MhrRuntimePrincipalError("Runtime 审计主体类型不受支持")
    if not isinstance(actor_id, str) or not actor_id.strip() or len(actor_id) > 128:
        raise MhrRuntimePrincipalError("Runtime 审计责任主体不能为空且不得超过 128 字符")


def _record_lifecycle_event(
    db: Session,
    *,
    runtime_id: str,
    actor_type: str,
    actor_id: str,
    action: str,
    key_id: str | None = None,
    reason: str | None = None,
    details: dict | None = None,
    now: datetime,
) -> None:
    """追加审计事件；与主体/密钥变更共用调用方事务，不提交。"""
    _validate_audit_actor(actor_type, actor_id)
    db.add(MhrRuntimeAuditEventRecord(
        event_id=str(uuid4()),
        runtime_id=runtime_id,
        key_id=key_id,
        actor_type=actor_type,
        actor_id=actor_id.strip(),
        action=action,
        reason=reason,
        details=details or {},
        created_at=now,
    ))
    db.flush()


def register_runtime_principal(
    db: Session,
    *,
    runtime_id: str,
    entity_id: str,
    simulation_id: str,
    rig_id: str,
    scopes: list[str],
    actor_type: str,
    actor_id: str,
    expires_at: datetime | None = None,
    now: datetime | None = None,
) -> MhrRuntimePrincipalRecord:
    """登记严格绑定单个 Life / Simulation / Rig 的 Runtime 主体。"""
    _validate_audit_actor(actor_type, actor_id)
    _validate_identifier(runtime_id, "runtime_id")
    if not entity_id or not simulation_id or not rig_id:
        raise MhrRuntimePrincipalError("Life、Simulation 和 Rig 绑定字段不能为空")
    if (
        not isinstance(scopes, list)
        or not scopes
        or any(not isinstance(scope, str) for scope in scopes)
        or len(scopes) != len(set(scopes))
    ):
        raise MhrRuntimePrincipalError("Runtime scopes 必须是非空、字符串且无重复的数组")
    if any(scope not in _ALLOWED_SCOPES for scope in scopes):
        raise MhrRuntimePrincipalError("Runtime 当前只允许 pose_frame:write 授权范围")
    current_time = _utc(now or datetime.now(timezone.utc))
    _validate_future_expiry(expires_at, current_time)

    if db.get(LifeRecord, entity_id) is None:
        raise MhrRuntimePrincipalError("目标 Life 不存在")
    simulation = db.get(SimulationSessionRecord, simulation_id)
    if simulation is None or simulation.entity_id != entity_id:
        raise MhrRuntimePrincipalError("Simulation 不属于指定 Life")
    rig = db.get(BodyRigRecord, rig_id)
    if (
        rig is None
        or rig.entity_id != entity_id
        or rig.simulation_id != simulation_id
        or rig.rig_format != "mhr_global_converted_v1"
    ):
        raise MhrRuntimePrincipalError("Rig 不存在、绑定不一致或不是受支持的 MHR Rig")

    if db.get(MhrRuntimePrincipalRecord, runtime_id) is not None:
        raise MhrRuntimePrincipalError("runtime_id 已存在；不得覆盖主体身份或绑定")

    record = MhrRuntimePrincipalRecord(
        runtime_id=runtime_id,
        entity_id=entity_id,
        simulation_id=simulation_id,
        rig_id=rig_id,
        scopes=list(scopes),
        status="active",
        created_at=current_time,
        expires_at=_utc(expires_at) if expires_at is not None else None,
    )
    db.add(record)
    db.flush()
    _record_lifecycle_event(
        db, runtime_id=runtime_id, actor_type=actor_type, actor_id=actor_id,
        action="principal_registered", details={"entity_id": entity_id, "simulation_id": simulation_id, "rig_id": rig_id, "scopes": list(scopes)}, now=current_time,
    )
    return record


def register_runtime_key(
    db: Session,
    *,
    runtime_id: str,
    key_id: str,
    secret: bytes,
    actor_type: str,
    actor_id: str,
    expires_at: datetime | None = None,
    now: datetime | None = None,
) -> MhrRuntimeKeyRecord:
    """登记密钥版本元数据；数据库只保存 SHA-256 指纹，不保存密钥。"""
    _validate_audit_actor(actor_type, actor_id)
    _validate_identifier(runtime_id, "runtime_id")
    _validate_identifier(key_id, "key_id")
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise MhrRuntimePrincipalError("Runtime HMAC 密钥至少需要 32 字节")
    current_time = _utc(now or datetime.now(timezone.utc))
    _validate_future_expiry(expires_at, current_time)
    principal = db.scalar(select(MhrRuntimePrincipalRecord).where(
        MhrRuntimePrincipalRecord.runtime_id == runtime_id
    ).with_for_update())
    if principal is None or principal.status != "active":
        raise MhrRuntimePrincipalError("Runtime 主体不存在或已撤销")
    if principal.expires_at is not None and _utc(principal.expires_at) <= current_time:
        raise MhrRuntimePrincipalError("Runtime 主体已过期")
    existing = db.scalar(select(MhrRuntimeKeyRecord).where(
        MhrRuntimeKeyRecord.runtime_id == runtime_id,
        MhrRuntimeKeyRecord.key_id == key_id,
    ))
    if existing is not None:
        raise MhrRuntimePrincipalError("该 Runtime 的 key_id 已登记；轮换必须使用新 key_id")
    record = MhrRuntimeKeyRecord(
        key_record_id=str(uuid4()),
        runtime_id=runtime_id,
        key_id=key_id,
        secret_fingerprint=hashlib.sha256(secret).hexdigest(),
        status="active",
        created_at=current_time,
        expires_at=_utc(expires_at) if expires_at is not None else None,
    )
    db.add(record)
    db.flush()
    _record_lifecycle_event(
        db, runtime_id=runtime_id, actor_type=actor_type, actor_id=actor_id,
        action="key_registered", key_id=key_id, details={"expires_at": record.expires_at.isoformat() if record.expires_at else None}, now=current_time,
    )
    return record


def resolve_active_runtime_credential(
    db: Session,
    *,
    runtime_id: str,
    key_id: str,
    secret: bytes,
    required_scope: str,
    now: datetime | None = None,
) -> tuple[MhrRuntimePrincipalRecord, MhrRuntimeKeyRecord]:
    """按数据库主体/密钥状态核对部署密钥；不验证 HTTP 签名或消费 nonce。"""
    current_time = _utc(now or datetime.now(timezone.utc))
    principal = db.scalar(select(MhrRuntimePrincipalRecord).where(
        MhrRuntimePrincipalRecord.runtime_id == runtime_id
    ).with_for_update())
    if principal is None or principal.status != "active":
        raise MhrRuntimePrincipalError("Runtime 主体不存在或已撤销")
    if principal.expires_at is not None and _utc(principal.expires_at) <= current_time:
        raise MhrRuntimePrincipalError("Runtime 主体已过期")
    if required_scope not in principal.scopes:
        raise MhrRuntimePrincipalError("Runtime 主体未获所需操作范围授权")
    key = db.scalar(select(MhrRuntimeKeyRecord).where(
        MhrRuntimeKeyRecord.runtime_id == runtime_id,
        MhrRuntimeKeyRecord.key_id == key_id,
    ).with_for_update())
    if key is None or key.status != "active":
        raise MhrRuntimePrincipalError("Runtime 密钥版本不存在或已撤销")
    if key.expires_at is not None and _utc(key.expires_at) <= current_time:
        raise MhrRuntimePrincipalError("Runtime 密钥版本已过期")
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise MhrRuntimePrincipalError("Runtime HMAC 密钥无效")
    supplied_fingerprint = hashlib.sha256(secret).hexdigest()
    if not hmac.compare_digest(supplied_fingerprint, key.secret_fingerprint):
        raise MhrRuntimePrincipalError("Runtime 密钥与登记指纹不匹配")
    return principal, key


def revoke_runtime_principal(
    db: Session,
    *,
    runtime_id: str,
    reason: str,
    actor_type: str,
    actor_id: str,
    now: datetime | None = None,
) -> MhrRuntimePrincipalRecord:
    _validate_audit_actor(actor_type, actor_id)
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise MhrRuntimePrincipalError("Runtime 主体撤销原因必填且不得超过 2000 字符")
    principal = db.scalar(select(MhrRuntimePrincipalRecord).where(
        MhrRuntimePrincipalRecord.runtime_id == runtime_id
    ).with_for_update())
    if principal is None:
        raise MhrRuntimePrincipalError("Runtime 主体不存在")
    if principal.status != "active":
        raise MhrRuntimePrincipalError("Runtime 主体已经撤销")
    principal.status = "revoked"
    principal.revoked_at = _utc(now or datetime.now(timezone.utc))
    principal.revocation_reason = reason.strip()
    db.flush()
    _record_lifecycle_event(
        db, runtime_id=runtime_id, actor_type=actor_type, actor_id=actor_id,
        action="principal_revoked", reason=reason.strip(), now=principal.revoked_at,
    )
    return principal


def revoke_runtime_key(
    db: Session,
    *,
    runtime_id: str,
    key_id: str,
    reason: str,
    actor_type: str,
    actor_id: str,
    now: datetime | None = None,
) -> MhrRuntimeKeyRecord:
    _validate_audit_actor(actor_type, actor_id)
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise MhrRuntimePrincipalError("Runtime 密钥撤销原因必填且不得超过 2000 字符")
    key = db.scalar(select(MhrRuntimeKeyRecord).where(
        MhrRuntimeKeyRecord.runtime_id == runtime_id,
        MhrRuntimeKeyRecord.key_id == key_id,
    ).with_for_update())
    if key is None:
        raise MhrRuntimePrincipalError("Runtime 密钥版本不存在")
    if key.status != "active":
        raise MhrRuntimePrincipalError("Runtime 密钥版本已经撤销")
    key.status = "revoked"
    key.revoked_at = _utc(now or datetime.now(timezone.utc))
    db.flush()
    _record_lifecycle_event(
        db, runtime_id=runtime_id, actor_type=actor_type, actor_id=actor_id,
        action="key_revoked", key_id=key_id, reason=reason.strip(), now=key.revoked_at,
    )
    return key



def consume_runtime_nonce(
    db: Session,
    *,
    runtime_id: str,
    key_id: str,
    nonce: str,
    request_sha256: str,
    now: datetime | None = None,
    retention_seconds: int = 600,
) -> MhrRuntimeNonceRecord:
    """在调用方事务中原子消费 nonce；不提交事务。

    数据库唯一约束 (runtime_id, nonce) 是跨进程/worker 的最终防重放仲裁。
    内层 savepoint 让重复 nonce 失败时调用方事务仍可安全回滚或返回。
    """
    _validate_identifier(runtime_id, "runtime_id")
    _validate_identifier(key_id, "key_id")
    if not isinstance(nonce, str) or not 22 <= len(nonce) <= 128:
        raise MhrRuntimePrincipalError("nonce 长度不合法")
    if (
        not isinstance(request_sha256, str)
        or len(request_sha256) != 64
        or any(char not in "0123456789abcdef" for char in request_sha256)
    ):
        raise MhrRuntimePrincipalError("request_sha256 必须是小写 SHA-256 摘要")
    if isinstance(retention_seconds, bool) or not isinstance(retention_seconds, int) or retention_seconds < 600:
        raise MhrRuntimePrincipalError("nonce 保留时间不得少于 600 秒")
    current_time = _utc(now or datetime.now(timezone.utc))
    record = MhrRuntimeNonceRecord(
        nonce_record_id=str(uuid4()),
        runtime_id=runtime_id,
        key_id=key_id,
        nonce=nonce,
        request_sha256=request_sha256,
        created_at=current_time,
        expires_at=current_time + timedelta(seconds=retention_seconds),
    )
    try:
        with db.begin_nested():
            db.add(record)
            db.flush()
    except IntegrityError as exc:
        raise MhrRuntimePrincipalError("Runtime nonce 已使用，拒绝重放请求") from exc
    return record


def purge_expired_runtime_nonces(
    db: Session,
    *,
    now: datetime | None = None,
    batch_size: int = 1000,
) -> int:
    """清理已超过保留期的 nonce；不提交调用方事务。"""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 10000:
        raise MhrRuntimePrincipalError("nonce 清理批量大小必须在 1 到 10000 之间")
    current_time = _utc(now or datetime.now(timezone.utc))
    expired_ids = db.scalars(
        select(MhrRuntimeNonceRecord.nonce_record_id)
        .where(MhrRuntimeNonceRecord.expires_at <= current_time)
        .order_by(MhrRuntimeNonceRecord.expires_at)
        .limit(batch_size)
    ).all()
    if not expired_ids:
        return 0
    result = db.execute(
        delete(MhrRuntimeNonceRecord).where(
            MhrRuntimeNonceRecord.nonce_record_id.in_(expired_ids)
        )
    )
    return int(result.rowcount or 0)
