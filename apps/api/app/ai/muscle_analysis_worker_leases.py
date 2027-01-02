"""分析 Worker 任务领取与短期租约；不提供重试或沙箱执行能力。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import (
    MuscleAnalysisWorkerCredentialRecord,
    MuscleAnalysisWorkerTaskLeaseRecord,
    MuscleParameterAnalysisRunRecord,
)
from .muscle_analysis_worker_auth import (
    WORKER_SCOPE_TASK_CLAIM,
)
from .muscle_parameter_analysis_run_lifecycle import (
    AnalysisRunLifecycleError,
    append_analysis_run_event,
    read_analysis_run_event_chain,
)


class AnalysisWorkerLeaseError(ValueError):
    """分析 Worker 任务租约无效或不允许操作。"""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def claim_analysis_worker_task(
    db: Session, *, worker_id: str, key_id: str,
    lease_duration_seconds: int = 120,
    now: datetime | None = None,
) -> dict:
    """原子领取一个 queued 运行；调用方必须与 HMAC nonce 在同一事务中提交。"""
    if not isinstance(worker_id, str) or not worker_id or len(worker_id) > 128:
        raise AnalysisWorkerLeaseError("Worker 身份无效")
    if not isinstance(key_id, str) or not key_id or len(key_id) > 128:
        raise AnalysisWorkerLeaseError("Worker key_id 无效")
    if isinstance(lease_duration_seconds, bool) or not isinstance(lease_duration_seconds, int) or not 30 <= lease_duration_seconds <= 3600:
        raise AnalysisWorkerLeaseError("租约时长必须在 30 至 3600 秒之间")
    current = _utc(now or datetime.now(timezone.utc))

    credential = db.scalar(
        select(MuscleAnalysisWorkerCredentialRecord)
        .where(
            MuscleAnalysisWorkerCredentialRecord.worker_id == worker_id,
            MuscleAnalysisWorkerCredentialRecord.key_id == key_id,
        )
        .with_for_update()
    )
    if (
        credential is None or credential.status != "active"
        or (credential.expires_at is not None and _utc(credential.expires_at) <= current)
        or WORKER_SCOPE_TASK_CLAIM not in (credential.scopes_json or [])
    ):
        raise AnalysisWorkerLeaseError("Worker 凭证无效、已过期或缺少任务领取权限")

    # PostgreSQL 行锁阻止多个 Worker 同时读取并领取同一运行。
    # SQLite 不提供等价 FOR UPDATE 语义；并发冲突由唯一约束/事务失败关闭。
    candidates = db.scalars(
        select(MuscleParameterAnalysisRunRecord)
        .order_by(MuscleParameterAnalysisRunRecord.created_at.asc(), MuscleParameterAnalysisRunRecord.run_id.asc())
        .with_for_update()
    ).all()
    selected = None
    # 逐条验证事件链；损坏链由 read_analysis_run_event_chain 失败关闭，
    # 不能跳过异常任务继续领取后续任务。
    for candidate in candidates:
        chain = read_analysis_run_event_chain(db, run_id=candidate.run_id)
        if chain and chain[-1]["to_status"] == "queued":
            selected = candidate
            break
    if selected is None:
        raise AnalysisWorkerLeaseError("当前没有可领取的 queued 分析任务")

    lease_token = secrets.token_urlsafe(32)
    lease = MuscleAnalysisWorkerTaskLeaseRecord(
        lease_id=str(uuid4()),
        run_id=selected.run_id,
        worker_id=worker_id,
        credential_id=credential.credential_id,
        lease_token_sha256=hashlib.sha256(lease_token.encode("ascii")).hexdigest(),
        attempt_count=1,
        heartbeat_at=current,
        expires_at=current + timedelta(seconds=lease_duration_seconds),
        created_at=current,
        updated_at=current,
    )
    try:
        db.add(lease)
        db.flush()
        append_analysis_run_event(
            db, run_id=selected.run_id, actor_id=worker_id,
            to_status="running", reason="Worker 已领取任务并建立租约", now=current,
        )
        db.flush()
    except (IntegrityError, AnalysisRunLifecycleError) as exc:
        # 不在服务层吞掉/提交事务；HTTP 调用方必须 rollback 整个事务。
        raise AnalysisWorkerLeaseError("任务领取发生并发冲突或生命周期状态不允许") from exc
    return {
        "run_id": selected.run_id,
        "lease_id": lease.lease_id,
        "lease_token": lease_token,
        "expires_at": lease.expires_at,
        "attempt_count": lease.attempt_count,
    }


def validate_analysis_worker_lease(
    db: Session, *, run_id: str, worker_id: str, credential_id: str,
    lease_token: str, now: datetime | None = None,
) -> MuscleAnalysisWorkerTaskLeaseRecord:
    """验证当前租约持有者、凭证与期限，不延长租约。"""
    if not isinstance(lease_token, str) or len(lease_token) < 32:
        raise AnalysisWorkerLeaseError("租约令牌无效")
    current = _utc(now or datetime.now(timezone.utc))
    lease = db.scalar(
        select(MuscleAnalysisWorkerTaskLeaseRecord)
        .where(MuscleAnalysisWorkerTaskLeaseRecord.run_id == run_id)
        .with_for_update()
    )
    if (
        lease is None or lease.worker_id != worker_id
        or lease.credential_id != credential_id
    ):
        raise AnalysisWorkerLeaseError("任务租约不存在或不属于当前 Worker 凭证")
    if lease.resolved_at is not None:
        raise AnalysisWorkerLeaseError("任务租约已解决，不能继续使用")
    supplied_hash = hashlib.sha256(lease_token.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(supplied_hash, lease.lease_token_sha256):
        raise AnalysisWorkerLeaseError("租约令牌不匹配")
    credential = db.scalar(
        select(MuscleAnalysisWorkerCredentialRecord)
        .where(
            MuscleAnalysisWorkerCredentialRecord.credential_id == credential_id,
            MuscleAnalysisWorkerCredentialRecord.worker_id == worker_id,
        )
        .with_for_update()
    )
    if (
        credential is None or credential.status != "active"
        or (credential.expires_at is not None and _utc(credential.expires_at) <= current)
        or WORKER_SCOPE_TASK_CLAIM not in (credential.scopes_json or [])
    ):
        raise AnalysisWorkerLeaseError("Worker 凭证已撤销、过期或不再具备任务租约权限")
    if _utc(lease.expires_at) <= current:
        raise AnalysisWorkerLeaseError("任务租约已过期")
    return lease


def heartbeat_analysis_worker_lease(
    db: Session, *, run_id: str, worker_id: str, lease_token: str,
    lease_duration_seconds: int = 120,
    now: datetime | None = None,
) -> MuscleAnalysisWorkerTaskLeaseRecord:
    """仅当前租约持有者可续租；每次续租均重新核验原凭证状态。"""
    if isinstance(lease_duration_seconds, bool) or not isinstance(lease_duration_seconds, int) or not 30 <= lease_duration_seconds <= 3600:
        raise AnalysisWorkerLeaseError("租约时长必须在 30 至 3600 秒之间")
    if not isinstance(lease_token, str) or len(lease_token) < 32:
        raise AnalysisWorkerLeaseError("租约令牌无效")
    current = _utc(now or datetime.now(timezone.utc))
    lease = db.scalar(
        select(MuscleAnalysisWorkerTaskLeaseRecord)
        .where(MuscleAnalysisWorkerTaskLeaseRecord.run_id == run_id)
        .with_for_update()
    )
    if lease is None or lease.worker_id != worker_id:
        raise AnalysisWorkerLeaseError("任务租约不存在或不属于当前 Worker")
    if lease.resolved_at is not None:
        raise AnalysisWorkerLeaseError("任务租约已解决，不能继续续租")
    supplied_hash = hashlib.sha256(lease_token.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(supplied_hash, lease.lease_token_sha256):
        raise AnalysisWorkerLeaseError("租约令牌不匹配")

    credential = db.scalar(
        select(MuscleAnalysisWorkerCredentialRecord)
        .where(
            MuscleAnalysisWorkerCredentialRecord.credential_id == lease.credential_id,
            MuscleAnalysisWorkerCredentialRecord.worker_id == worker_id,
        )
        .with_for_update()
    )
    if (
        credential is None or credential.status != "active"
        or (credential.expires_at is not None and _utc(credential.expires_at) <= current)
        or WORKER_SCOPE_TASK_CLAIM not in (credential.scopes_json or [])
    ):
        raise AnalysisWorkerLeaseError("Worker 凭证已撤销、过期或不再具备任务租约权限")
    if _utc(lease.expires_at) <= current:
        raise AnalysisWorkerLeaseError("任务租约已过期，不能续租")
    lease.heartbeat_at = current
    lease.expires_at = current + timedelta(seconds=lease_duration_seconds)
    lease.updated_at = current
    db.flush()
    return lease



def fail_expired_analysis_worker_leases(
    db: Session, *, now: datetime | None = None, batch_size: int = 100,
) -> int:
    """将已过期且仍处于 running 的运行安全终止；不自动重试或重新排队。"""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 500:
        raise AnalysisWorkerLeaseError("过期租约清理批次大小必须在 1 至 500 之间")
    current = _utc(now or datetime.now(timezone.utc))
    leases = db.scalars(
        select(MuscleAnalysisWorkerTaskLeaseRecord)
         .where(
            MuscleAnalysisWorkerTaskLeaseRecord.expires_at <= current,
            MuscleAnalysisWorkerTaskLeaseRecord.resolved_at.is_(None),
        )
        .order_by(
            MuscleAnalysisWorkerTaskLeaseRecord.expires_at.asc(),
            MuscleAnalysisWorkerTaskLeaseRecord.lease_id.asc(),
        )
        .limit(batch_size)
        .with_for_update()
    ).all()
    failed = 0
    for lease in leases:
        try:
            chain = read_analysis_run_event_chain(db, run_id=lease.run_id)
        except AnalysisRunLifecycleError as exc:
            raise AnalysisWorkerLeaseError("过期租约对应的生命周期事件链校验失败，已停止本批处理") from exc
        if not chain or chain[-1]["to_status"] != "running":
            lease.resolved_at = current
            continue
        try:
            append_analysis_run_event(
                db, run_id=lease.run_id,
                actor_id="analysis-worker-lease-sweeper",
                to_status="failed",
                reason="Worker 租约过期，运行已安全终止；系统不会自动重试",
                now=current,
            )
        except AnalysisRunLifecycleError as exc:
            raise AnalysisWorkerLeaseError("过期 Worker 运行状态迁移失败，已停止本批处理") from exc
        lease.resolved_at = current
        failed += 1
    db.flush()
    return failed

def complete_analysis_worker_task(db: Session, *, run_id: str, worker_id: str,
    credential_id: str, lease_token: str, now: datetime | None = None) -> dict:
    """完成运行；生命周期层强制要求指标与验证报告两类产物。"""
    current = _utc(now or datetime.now(timezone.utc))
    lease = validate_analysis_worker_lease(db, run_id=run_id, worker_id=worker_id,
        credential_id=credential_id, lease_token=lease_token, now=current)
    try:
        event = append_analysis_run_event(db, run_id=run_id, actor_id=worker_id,
            to_status="completed", reason="Worker 已上传必需产物并请求完成", now=current)
    except AnalysisRunLifecycleError as exc:
        raise AnalysisWorkerLeaseError("运行缺少必需产物或生命周期不允许完成") from exc
    lease.resolved_at = current
    lease.updated_at = current
    db.flush()
    return event


def fail_analysis_worker_task(db: Session, *, run_id: str, worker_id: str,
    credential_id: str, lease_token: str, reason: str, now: datetime | None = None) -> dict:
    """由当前有效租约持有者显式终止失败任务，不自动重试。"""
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 512:
        raise AnalysisWorkerLeaseError("任务失败原因必须为 1 至 512 个字符")
    current = _utc(now or datetime.now(timezone.utc))
    lease = validate_analysis_worker_lease(db, run_id=run_id, worker_id=worker_id,
        credential_id=credential_id, lease_token=lease_token, now=current)
    try:
        event = append_analysis_run_event(db, run_id=run_id, actor_id=worker_id,
            to_status="failed", reason=reason.strip(), now=current)
    except AnalysisRunLifecycleError as exc:
        raise AnalysisWorkerLeaseError("运行生命周期不允许标记失败") from exc
    lease.resolved_at = current
    lease.updated_at = current
    db.flush()
    return event
