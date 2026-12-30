"""MHR 映射审核权限判定；不提供自助授予审核员权限的入口。"""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MhrReviewerGrantRecord, UserRecord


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
