"""MHR 映射审核权限判定；不提供自助授予审核员权限的入口。"""
from datetime import datetime, timezone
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
