"""MHR 映射审核权限判定；不提供自助授予审核员权限的入口。"""
from datetime import datetime, timezone
from uuid import uuid4
import hmac
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MhrReviewerGrantRecord, UserRecord


_DEFAULT_API_AUTH_TOKEN_PLACEHOLDER = "replace-with-a-random-secret-at-least-32-characters-long"


class MhrReviewPermissionError(Exception):
    """调用者不具备执行 MHR 映射审核操作的权限。"""


def ensure_independent_reviewer(submitted_by: str, reviewer_id: str) -> None:
    """禁止映射提交者审批自己的映射。"""
    if not submitted_by or not reviewer_id:
        raise MhrReviewPermissionError("提交人和审核人身份不能为空")
    if submitted_by == reviewer_id:
        raise MhrReviewPermissionError("映射提交人不能审批自己的映射")


def _utc(value: datetime) -> datetime:
    # SQLite 可能返回无时区 datetime；数据库字段按 UTC 解释。
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def require_active_reviewer_grant(
    db: Session,
    user_id: str,
    model_family: str,
    now: datetime | None = None,
) -> MhrReviewerGrantRecord:
    """要求用户账户有效，且存在匹配模型范围、未撤销、未过期的审核员授权。"""
    if not user_id or not model_family:
        raise MhrReviewPermissionError("审核员身份和模型范围不能为空")

    user = db.get(UserRecord, user_id)
    if user is None or not user.is_active:
        raise MhrReviewPermissionError("审核员账户不存在或已停用")

    current_time = _utc(now or datetime.now(timezone.utc))
    grants = db.scalars(
        select(MhrReviewerGrantRecord)
        .where(
            MhrReviewerGrantRecord.user_id == user_id,
            MhrReviewerGrantRecord.model_family == model_family,
            MhrReviewerGrantRecord.status == "active",
        )
        .order_by(MhrReviewerGrantRecord.created_at.desc())
    ).all()

    for grant in grants:
        if grant.revoked_at is not None:
            continue
        if grant.expires_at is not None and _utc(grant.expires_at) <= current_time:
            continue
        return grant

    raise MhrReviewPermissionError("不存在有效且匹配当前模型范围的审核员授权")



def resolve_trusted_grantor(
    db: Session,
    supplied_admin_token: str,
) -> UserRecord:
    """将部署配置的管理员令牌绑定到显式配置的有效用户主体。

    管理员令牌本身不是用户身份；只有同时配置 MHR_REVIEW_GRANT_ADMIN_USER_ID，
    且该用户存在并启用时，才允许作为审核员授权操作的可审计授予者。
    """
    configured_token = os.getenv("API_AUTH_TOKEN", "")
    configured_user_id = os.getenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "")
    if (
        len(configured_token) < 32
        or hmac.compare_digest(
            configured_token, _DEFAULT_API_AUTH_TOKEN_PLACEHOLDER
        )
        or not supplied_admin_token
        or not hmac.compare_digest(supplied_admin_token, configured_token)
    ):
        raise MhrReviewPermissionError("管理员令牌无效或未配置")

    if not configured_user_id:
        raise MhrReviewPermissionError(
            "尚未配置审核员授权操作的可信责任人身份"
        )

    grantor = db.get(UserRecord, configured_user_id)
    if grantor is None or not grantor.is_active:
        raise MhrReviewPermissionError(
            "配置的审核员授权责任人不存在或已停用"
        )
    return grantor



def grant_reviewer_access(
    db: Session,
    supplied_admin_token: str,
    reviewer_user_id: str,
    model_family: str,
    grant_reason: str,
    expires_at: datetime | None = None,
) -> MhrReviewerGrantRecord:
    """由部署配置的可信责任人授予指定模型范围的审核权限。"""
    grantor = resolve_trusted_grantor(db, supplied_admin_token)
    if not reviewer_user_id or not model_family or not grant_reason.strip():
        raise MhrReviewPermissionError("审核员、模型范围和授予原因均为必填项")
    if reviewer_user_id == grantor.user_id:
        raise MhrReviewPermissionError("审核员授权责任人不能自行授予自己审核权限")
    if len(model_family) > 256 or len(grant_reason) > 2000:
        raise MhrReviewPermissionError("模型范围或授予原因超过允许长度")

    reviewer = db.get(UserRecord, reviewer_user_id)
    if reviewer is None or not reviewer.is_active:
        raise MhrReviewPermissionError("目标审核员账户不存在或已停用")

    current_time = datetime.now(timezone.utc)
    normalized_expiry = _utc(expires_at) if expires_at is not None else None
    if normalized_expiry is not None and normalized_expiry <= current_time:
        raise MhrReviewPermissionError("审核员授权到期时间必须晚于当前时间")

    active_grants = db.scalars(
        select(MhrReviewerGrantRecord).where(
            MhrReviewerGrantRecord.user_id == reviewer_user_id,
            MhrReviewerGrantRecord.model_family == model_family,
            MhrReviewerGrantRecord.status == "active",
            MhrReviewerGrantRecord.revoked_at.is_(None),
        )
    ).all()
    if any(
        grant.expires_at is None or _utc(grant.expires_at) > current_time
        for grant in active_grants
    ):
        raise MhrReviewPermissionError("该用户已具有此模型范围的有效审核员授权")

    record = MhrReviewerGrantRecord(
        grant_id=str(uuid4()),
        user_id=reviewer_user_id,
        model_family=model_family,
        status="active",
        granted_by=grantor.user_id,
        grant_reason=grant_reason.strip(),
        created_at=current_time,
        expires_at=normalized_expiry,
    )
    db.add(record)
    db.flush()
    return record


def revoke_reviewer_access(
    db: Session,
    supplied_admin_token: str,
    grant_id: str,
    revoke_reason: str,
) -> MhrReviewerGrantRecord:
    """由可信责任人撤销授权；保留原记录并写入撤销时间与责任人。"""
    grantor = resolve_trusted_grantor(db, supplied_admin_token)
    if not grant_id or not revoke_reason.strip():
        raise MhrReviewPermissionError("授权编号和撤销原因均为必填项")
    if len(revoke_reason) > 2000:
        raise MhrReviewPermissionError("撤销原因超过允许长度")

    grant = db.get(MhrReviewerGrantRecord, grant_id)
    if grant is None:
        raise MhrReviewPermissionError("审核员授权记录不存在")
    if grant.status != "active" or grant.revoked_at is not None:
        raise MhrReviewPermissionError("该审核员授权已经撤销或不可撤销")

    grant.status = "revoked"
    grant.revoked_at = datetime.now(timezone.utc)
    grant.revoked_by = grantor.user_id
    grant.revocation_reason = revoke_reason.strip()
    db.flush()
    return grant
