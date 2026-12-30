"""MHR 映射审核提交服务；只创建待审核版本，不授予动作执行权限。"""
import hashlib
import json
import re
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .mhr_mapping_document_schema import MhrMappingDocumentValidationError, validate_mhr_mapping_review_document

from ..models import (
    LifeRecord,
    MhrMappingReviewEventRecord,
    MhrMappingReviewRecord,
)


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class MhrMappingReviewSubmissionError(Exception):
    """映射审核提交不满足数据、权限或版本约束。"""


def _require_sha256(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise MhrMappingReviewSubmissionError(f"{field} 必须是 64 位小写 SHA-256")
    return value


def submit_mapping_review(
    db: Session,
    *,
    entity_id: str,
    submitter_user_id: str,
    model_family: str,
    mapping_document_json: str,
    mapping_document_sha256: str,
    source_model_sha256: str,
    source_reference_pose_sha256: str,
    target_rig_sha256: str,
    metadata_revision: str,
) -> MhrMappingReviewRecord:
    """校验实体所有权与文档摘要，创建新版本和首个 submitted 事件。

    资产摘要目前由提交者提供；本服务不声称已从可信资产存储重新读取资产字节。
    """
    if not entity_id or not submitter_user_id:
        raise MhrMappingReviewSubmissionError("数字人实体和提交用户不能为空")
    if not model_family or len(model_family) > 256:
        raise MhrMappingReviewSubmissionError("MHR 模型范围无效")
    if not metadata_revision or len(metadata_revision) > 128:
        raise MhrMappingReviewSubmissionError("Metadata 版本不能为空且不得超过 128 字符")
    if not isinstance(mapping_document_json, str) or not mapping_document_json:
        raise MhrMappingReviewSubmissionError("映射审核文档不能为空")
    if len(mapping_document_json.encode("utf-8")) > 1024 * 1024:
        raise MhrMappingReviewSubmissionError("映射审核文档超过 1 MiB")

    life = db.scalar(
        select(LifeRecord).where(
            LifeRecord.entity_id == entity_id,
            LifeRecord.owner_user_id == submitter_user_id,
        ).with_for_update()
    )
    if life is None:
        raise MhrMappingReviewSubmissionError("数字人实体不存在或不属于当前用户")

    try:
        validate_mhr_mapping_review_document(mapping_document_json)
    except MhrMappingDocumentValidationError as exc:
        raise MhrMappingReviewSubmissionError(str(exc)) from exc

    actual_document_sha = hashlib.sha256(
        mapping_document_json.encode("utf-8")
    ).hexdigest()
    supplied_document_sha = _require_sha256(
        mapping_document_sha256, "mapping_document_sha256"
    )
    if actual_document_sha != supplied_document_sha:
        raise MhrMappingReviewSubmissionError("映射文档 SHA-256 与原始内容不一致")

    source_model_sha256 = _require_sha256(source_model_sha256, "source_model_sha256")
    source_reference_pose_sha256 = _require_sha256(
        source_reference_pose_sha256, "source_reference_pose_sha256"
    )
    target_rig_sha256 = _require_sha256(target_rig_sha256, "target_rig_sha256")

    latest_revision = db.scalar(
        select(func.max(MhrMappingReviewRecord.document_revision)).where(
            MhrMappingReviewRecord.entity_id == entity_id,
            MhrMappingReviewRecord.model_family == model_family,
        )
    ) or 0
    revision = latest_revision + 1
    review_id = str(uuid4())
    review = MhrMappingReviewRecord(
        review_id=review_id,
        entity_id=entity_id,
        model_family=model_family,
        document_revision=revision,
        decision="pending",
        mapping_document_json=mapping_document_json,
        mapping_document_sha256=actual_document_sha,
        source_model_sha256=source_model_sha256,
        source_reference_pose_sha256=source_reference_pose_sha256,
        target_rig_sha256=target_rig_sha256,
        metadata_revision=metadata_revision,
        submitted_by=submitter_user_id,
    )
    db.add(review)
    db.flush()
    db.add(
        MhrMappingReviewEventRecord(
            event_id=str(uuid4()),
            review_id=review_id,
            event_sequence=1,
            event_type="submitted",
            actor_user_id=submitter_user_id,
            note="映射审核文档已提交，等待独立审核员审核",
        )
    )
    db.flush()
    return review
