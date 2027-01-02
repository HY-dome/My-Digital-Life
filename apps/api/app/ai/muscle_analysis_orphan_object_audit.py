"""内容寻址对象存储的孤立对象审计；本模块只生成候选清单，不自动删除。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MuscleExperimentalDataFileRecord,
    MuscleParameterAnalysisRunArtifactRecord,
)
from .muscle_experimental_data_files import (
    MuscleExperimentalDataFileError,
    MuscleExperimentalDataFileStore,
)

DEFAULT_ORPHAN_GRACE_SECONDS = 7 * 24 * 60 * 60


def audit_unreferenced_content_objects(
    db: Session,
    store: MuscleExperimentalDataFileStore,
    *,
    now: datetime | None = None,
    grace_seconds: int = DEFAULT_ORPHAN_GRACE_SECONDS,
    limit: int = 1000,
) -> dict:
    """返回超过保留期且不被任一目录引用的对象候选；绝不执行删除。

    对象存储同时服务实验数据文件和分析结果产物，因此必须联合检查两张目录表。
    只读审计无法消除“扫描后并发登记”的竞态，删除操作必须等待后续引入写入租约/
    对象级锁与事务协调后再开放。
    """
    if not isinstance(grace_seconds, int) or grace_seconds < DEFAULT_ORPHAN_GRACE_SECONDS:
        raise ValueError("孤立对象审计保留期不得少于 7 天")
    if not isinstance(limit, int) or limit < 1 or limit > 10000:
        raise ValueError("审计结果条数限制必须在 1 到 10000 之间")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("审计时间必须包含时区")
    cutoff = current.astimezone(timezone.utc) - timedelta(seconds=grace_seconds)

    referenced = set(db.scalars(
        select(MuscleExperimentalDataFileRecord.storage_key)
    ).all())
    referenced.update(db.scalars(
        select(MuscleParameterAnalysisRunArtifactRecord.storage_key)
    ).all())

    try:
        objects = store.list_content_objects()
    except MuscleExperimentalDataFileError:
        raise

    candidates = []
    for item in objects:
        modified_at = item["modified_at"]
        if modified_at.tzinfo is None:
            modified_at = modified_at.replace(tzinfo=timezone.utc)
        if modified_at >= cutoff or item["storage_key"] in referenced:
            continue
        candidates.append({
            "storage_key": item["storage_key"],
            "byte_length": item["byte_length"],
            "modified_at": modified_at.astimezone(timezone.utc).isoformat(),
            "age_seconds": max(0, int((current.astimezone(timezone.utc) - modified_at).total_seconds())),
            "action": "review_only",
        })
        if len(candidates) >= limit:
            break

    return {
        "mode": "read_only_audit",
        "grace_seconds": grace_seconds,
        "scanned_objects": len(objects),
        "referenced_objects": len(referenced),
        "candidate_count": len(candidates),
        "candidates": candidates,
        "deletion_performed": False,
        "deletion_enabled": False,
    }
