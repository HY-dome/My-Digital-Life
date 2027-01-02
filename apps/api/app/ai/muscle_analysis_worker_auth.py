"""独立肌肉分析 Worker HMAC 身份、授权与防重放协议。"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import MuscleAnalysisWorkerCredentialRecord, MuscleAnalysisWorkerNonceRecord

WORKER_SCOPE_ARTIFACT_WRITE = "analysis_artifact:write"
WORKER_SCOPE_TASK_CLAIM = "analysis_task:claim"
WORKER_SCOPE_INPUT_READ = "analysis_input:read"
_ALLOWED_SCOPES = frozenset({WORKER_SCOPE_ARTIFACT_WRITE, WORKER_SCOPE_TASK_CLAIM, WORKER_SCOPE_INPUT_READ})
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{22,128}$")
_SIGNATURE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_PROTOCOL = "MDL-MUSCLE-ANALYSIS-WORKER-V1"


class AnalysisWorkerAuthError(ValueError):
    """分析 Worker 身份、签名、授权或防重放验证失败。"""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise AnalysisWorkerAuthError(f"{field} 格式无效")
    return value


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_b64url(value: str, field: str) -> bytes:
    if not isinstance(value, str) or not _NONCE_PATTERN.fullmatch(value):
        raise AnalysisWorkerAuthError(f"{field} 必须是无填充 Base64URL")
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * ((4 - len(value) % 4) % 4))
    except (ValueError, binascii.Error) as exc:
        raise AnalysisWorkerAuthError(f"{field} 编码无效") from exc
    if _b64url(decoded) != value:
        raise AnalysisWorkerAuthError(f"{field} 编码不规范")
    return decoded


def parse_analysis_worker_keyring(raw: str) -> dict[tuple[str, str], bytes]:
    """解析 ANALYSIS_WORKER_HMAC_KEYRING_JSON；密钥仅存在于部署侧环境。"""
    if not isinstance(raw, str) or not raw.strip():
        raise AnalysisWorkerAuthError("分析 Worker HMAC keyring 未配置")
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AnalysisWorkerAuthError("分析 Worker keyring JSON 无效") from exc
    if not isinstance(entries, list) or not entries:
        raise AnalysisWorkerAuthError("分析 Worker keyring 必须是非空数组")
    result = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != {"worker_id", "key_id", "secret_base64"}:
            raise AnalysisWorkerAuthError(f"Worker keyring 第 {index} 项字段不符合规范")
        worker_id = _identifier(entry["worker_id"], "worker_id")
        key_id = _identifier(entry["key_id"], "key_id")
        try:
            secret = base64.b64decode(entry["secret_base64"].encode("ascii"), validate=True)
        except (AttributeError, UnicodeEncodeError, binascii.Error, ValueError) as exc:
            raise AnalysisWorkerAuthError(f"Worker keyring 第 {index} 项密钥编码无效") from exc
        if len(secret) < 32:
            raise AnalysisWorkerAuthError("分析 Worker HMAC 密钥至少需要 32 字节")
        pair = (worker_id, key_id)
        if pair in result:
            raise AnalysisWorkerAuthError("分析 Worker keyring 存在重复身份/密钥版本")
        result[pair] = secret
    return result


def register_analysis_worker_credential(
    db: Session, *, worker_id: str, key_id: str, secret: bytes,
    actor_id: str, scopes: list[str] | None = None,
    expires_at: datetime | None = None, now: datetime | None = None,
) -> MuscleAnalysisWorkerCredentialRecord:
    """由受信任部署流程登记 Worker；调用方负责提交事务。"""
    _identifier(worker_id, "worker_id")
    _identifier(key_id, "key_id")
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise AnalysisWorkerAuthError("Worker HMAC 密钥至少需要 32 字节")
    if not isinstance(actor_id, str) or not actor_id.strip() or len(actor_id) > 128:
        raise AnalysisWorkerAuthError("Worker 凭证登记责任主体无效")
    selected_scopes = [WORKER_SCOPE_ARTIFACT_WRITE] if scopes is None else scopes
    if (
        not isinstance(selected_scopes, list) or not selected_scopes
        or any(not isinstance(scope, str) for scope in selected_scopes)
        or len(selected_scopes) != len(set(selected_scopes))
        or any(scope not in _ALLOWED_SCOPES for scope in selected_scopes)
    ):
        raise AnalysisWorkerAuthError("Worker 授权范围为空、重复或不受支持")
    current = _utc(now or datetime.now(timezone.utc))
    if expires_at is not None and _utc(expires_at) <= current:
        raise AnalysisWorkerAuthError("Worker 凭证有效期必须晚于当前时间")
    record = MuscleAnalysisWorkerCredentialRecord(
        credential_id=str(uuid4()), worker_id=worker_id, key_id=key_id,
        secret_fingerprint=hashlib.sha256(secret).hexdigest(),
        scopes_json=list(selected_scopes), status="active",
        created_by_actor_id=actor_id.strip(), created_at=current,
        expires_at=_utc(expires_at) if expires_at else None,
    )
    db.add(record)
    try:
        db.flush()
    except IntegrityError as exc:
        raise AnalysisWorkerAuthError("Worker 身份与 key_id 已登记") from exc
    return record


def build_analysis_worker_canonical_message(
    *, method: str, canonical_path: str, body_sha256: str,
    timestamp: str, nonce: str, worker_id: str, key_id: str,
) -> bytes:
    if not isinstance(method, str) or not re.fullmatch(r"[A-Z]{3,16}", method):
        raise AnalysisWorkerAuthError("HTTP method 格式无效")
    if (
        not isinstance(canonical_path, str) or not canonical_path.startswith("/")
        or "?" in canonical_path or "#" in canonical_path
        or "\r" in canonical_path or "\n" in canonical_path
        or canonical_path.startswith("//")
    ):
        raise AnalysisWorkerAuthError("签名路径必须是无 query 的规范绝对路径")
    if not isinstance(body_sha256, str) or not _SHA256_PATTERN.fullmatch(body_sha256):
        raise AnalysisWorkerAuthError("请求体 SHA-256 格式无效")
    if not isinstance(timestamp, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,11})", timestamp):
        raise AnalysisWorkerAuthError("timestamp 必须是规范 Unix 秒整数")
    nonce_bytes = _decode_b64url(nonce, "nonce")
    if len(nonce_bytes) < 16:
        raise AnalysisWorkerAuthError("nonce 至少需要 16 字节随机值")
    _identifier(worker_id, "worker_id")
    _identifier(key_id, "key_id")
    fields = (_PROTOCOL, method, canonical_path, body_sha256, timestamp, nonce, worker_id, key_id)
    return "\n".join(fields).encode("utf-8")


def sign_analysis_worker_request(secret: bytes, **fields: str) -> str:
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise AnalysisWorkerAuthError("Worker HMAC 密钥至少需要 32 字节")
    return _b64url(hmac.new(secret, build_analysis_worker_canonical_message(**fields), hashlib.sha256).digest())


def authenticate_analysis_worker_request(
    db: Session, *, keyring: dict[tuple[str, str], bytes],
    worker_id: str, key_id: str, method: str, canonical_path: str,
    body: bytes, timestamp: str, nonce: str, signature: str,
    required_scope: str = WORKER_SCOPE_ARTIFACT_WRITE,
    now: datetime | None = None, max_skew_seconds: int = 60,
    nonce_retention_seconds: int = 600,
) -> MuscleAnalysisWorkerCredentialRecord:
    """验证部署密钥、DB 指纹、授权、签名与一次性 nonce；不提交调用方事务。"""
    if required_scope not in _ALLOWED_SCOPES:
        raise AnalysisWorkerAuthError("请求所需 Worker scope 不受支持")
    if isinstance(max_skew_seconds, bool) or not isinstance(max_skew_seconds, int) or max_skew_seconds < 0:
        raise AnalysisWorkerAuthError("时间窗口配置无效")
    if isinstance(nonce_retention_seconds, bool) or not isinstance(nonce_retention_seconds, int) or nonce_retention_seconds < 600:
        raise AnalysisWorkerAuthError("nonce 保留期不得少于 600 秒")
    current = _utc(now or datetime.now(timezone.utc))
    try:
        request_time = int(timestamp)
    except (TypeError, ValueError) as exc:
        raise AnalysisWorkerAuthError("timestamp 无效") from exc
    if abs(int(current.timestamp()) - request_time) > max_skew_seconds:
        raise AnalysisWorkerAuthError("Worker 请求时间戳超出允许窗口")
    secret = keyring.get((worker_id, key_id))
    if secret is None:
        raise AnalysisWorkerAuthError("Worker 身份或密钥版本未配置")
    record = db.scalar(select(MuscleAnalysisWorkerCredentialRecord).where(
        MuscleAnalysisWorkerCredentialRecord.worker_id == worker_id,
        MuscleAnalysisWorkerCredentialRecord.key_id == key_id,
    ).with_for_update())
    if record is None or record.status != "active":
        raise AnalysisWorkerAuthError("Worker 凭证不存在或已撤销")
    if record.expires_at is not None and _utc(record.expires_at) <= current:
        raise AnalysisWorkerAuthError("Worker 凭证已过期")
    if required_scope not in record.scopes_json:
        raise AnalysisWorkerAuthError("Worker 未获所需操作授权")
    if not hmac.compare_digest(hashlib.sha256(secret).hexdigest(), record.secret_fingerprint):
        raise AnalysisWorkerAuthError("Worker 部署密钥与数据库指纹不匹配")
    digest = hashlib.sha256(body).hexdigest()
    fields = dict(
        method=method, canonical_path=canonical_path, body_sha256=digest,
        timestamp=timestamp, nonce=nonce, worker_id=worker_id, key_id=key_id,
    )
    expected = sign_analysis_worker_request(secret, **fields)
    if not isinstance(signature, str) or not _SIGNATURE_PATTERN.fullmatch(signature):
        raise AnalysisWorkerAuthError("Worker signature 格式无效")
    try:
        supplied = base64.urlsafe_b64decode(signature + "=")
    except (ValueError, binascii.Error) as exc:
        raise AnalysisWorkerAuthError("Worker signature 编码无效") from exc
    if len(supplied) != 32 or _b64url(supplied) != signature:
        raise AnalysisWorkerAuthError("Worker signature 长度或编码无效")
    if not hmac.compare_digest(base64.urlsafe_b64decode(expected + "="), supplied):
        raise AnalysisWorkerAuthError("Worker 请求签名不匹配")
    nonce_bytes = _decode_b64url(nonce, "nonce")
    if len(nonce_bytes) < 16:
        raise AnalysisWorkerAuthError("nonce 至少需要 16 字节随机值")
    nonce_record = MuscleAnalysisWorkerNonceRecord(
        nonce_record_id=str(uuid4()), credential_id=record.credential_id,
        worker_id=worker_id, key_id=key_id, nonce=nonce,
        request_sha256=digest, created_at=current,
        expires_at=current + timedelta(seconds=nonce_retention_seconds),
    )
    try:
        with db.begin_nested():
            db.add(nonce_record)
            db.flush()
    except IntegrityError as exc:
        raise AnalysisWorkerAuthError("Worker nonce 已使用，拒绝重放请求") from exc
    return record



def revoke_analysis_worker_credential(
    db: Session, *, worker_id: str, key_id: str,
    actor_id: str, now: datetime | None = None,
) -> MuscleAnalysisWorkerCredentialRecord:
    """由可信管理流程撤销指定 Worker 密钥；调用方负责提交事务。"""
    _identifier(worker_id, "worker_id")
    _identifier(key_id, "key_id")
    if not isinstance(actor_id, str) or not actor_id.strip() or len(actor_id) > 128:
        raise AnalysisWorkerAuthError("Worker 凭证撤销责任主体无效")
    record = db.scalar(select(MuscleAnalysisWorkerCredentialRecord).where(
        MuscleAnalysisWorkerCredentialRecord.worker_id == worker_id,
        MuscleAnalysisWorkerCredentialRecord.key_id == key_id,
    ).with_for_update())
    if record is None:
        raise AnalysisWorkerAuthError("Worker 凭证不存在")
    if record.status != "revoked":
        record.status = "revoked"
        record.revoked_at = _utc(now or datetime.now(timezone.utc))
        record.revoked_by_actor_id = actor_id.strip()
    return record


def purge_expired_analysis_worker_nonces(
    db: Session, *, now: datetime | None = None, batch_size: int = 500,
) -> int:
    """按批次清理已过期 nonce；不提交调用方事务，不触碰仍有效记录。"""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 10_000:
        raise AnalysisWorkerAuthError("nonce 清理批次大小必须在 1 至 10000 之间")
    current = _utc(now or datetime.now(timezone.utc))
    expired_ids = select(MuscleAnalysisWorkerNonceRecord.nonce_record_id).where(
        MuscleAnalysisWorkerNonceRecord.expires_at < current
    ).order_by(
        MuscleAnalysisWorkerNonceRecord.expires_at.asc(),
        MuscleAnalysisWorkerNonceRecord.nonce_record_id.asc(),
    ).limit(batch_size)
    result = db.execute(delete(MuscleAnalysisWorkerNonceRecord).where(
        MuscleAnalysisWorkerNonceRecord.nonce_record_id.in_(expired_ids)
    ))
    return max(0, int(result.rowcount or 0))
