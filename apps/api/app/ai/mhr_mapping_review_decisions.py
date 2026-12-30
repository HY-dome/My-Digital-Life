"""MHR 映射审核决定服务。

审核批准仅记录人工审核决定；本模块不签发签名凭证，也不授予动作执行权限。
"""
import hashlib
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..models import MhrMappingReviewEventRecord, MhrMappingReviewRecord
from .mhr_mapping_document_schema import (
    MhrMappingDocumentValidationError,
    validate_mhr_mapping_review_document,
)
from .mhr_review_permissions import (
    MhrReviewPermissionError,
    ensure_independent_reviewer,
    require_active_reviewer_grant,
)


class MhrMappingReviewDecisionError(ValueError):
    """审核决定不满足状态、权限或审核证据要求。"""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def decide_mapping_review(
    db: Session,
    *,
    review_id: str,
    entity_id: str,
    reviewer_user_id: str,
    decision: str,
    note: str,
) -> MhrMappingReviewRecord:
    """由具备模型范围授权的独立审核员对 pending 版本作一次性决定。"""
    if decision not in {"approved", "rejected"}:
        raise MhrMappingReviewDecisionError("审核决定只能是 approved 或 rejected")
    if not isinstance(note, str) or not note.strip() or len(note) > 2000:
        raise MhrMappingReviewDecisionError("审核说明必须填写，且不得超过 2000 字符", status_code=422)
    review = db.scalar(
        select(MhrMappingReviewRecord)
        .where(
            MhrMappingReviewRecord.review_id == review_id,
            MhrMappingReviewRecord.entity_id == entity_id,
        )
        .with_for_update()
    )
    if review is None:
        raise MhrMappingReviewDecisionError("映射审核记录不存在")
    if review.decision != "pending":
        raise MhrMappingReviewDecisionError("只有 pending 映射审核记录可以作出决定")
    try:
        ensure_independent_reviewer(review.submitted_by, reviewer_user_id)
        require_active_reviewer_grant(db, reviewer_user_id, review.model_family)
    except MhrReviewPermissionError as exc:
        raise MhrMappingReviewDecisionError(str(exc), status_code=403) from exc

    if decision == "approved":
        actual_digest = hashlib.sha256(review.mapping_document_json.encode("utf-8")).hexdigest()
        if actual_digest != review.mapping_document_sha256:
            raise MhrMappingReviewDecisionError("映射文档存储摘要不匹配，拒绝批准", status_code=422)
        try:
            document = validate_mhr_mapping_review_document(review.mapping_document_json)
        except MhrMappingDocumentValidationError as exc:
            raise MhrMappingReviewDecisionError(f"映射文档校验失败：{exc}", status_code=422) from exc
        if document["source_model"].get("sha256") != review.source_model_sha256:
            raise MhrMappingReviewDecisionError("源模型文档摘要与审核记录摘要不一致，拒绝批准", status_code=422)
        mappings = document.get("mappings", [])
        if not mappings:
            raise MhrMappingReviewDecisionError("没有任何映射记录，不能批准", status_code=422)
        for index, mapping in enumerate(mappings):
            evidence = mapping.get("evidence", {})
            if evidence.get("status") != "verified" or mapping.get("validationStatus") != "passed":
                raise MhrMappingReviewDecisionError(
                    f"映射 {index} 尚未具备 verified 来源证据和 passed 验证状态", status_code=422
                )

    changed = db.execute(
        update(MhrMappingReviewRecord)
        .where(
            MhrMappingReviewRecord.review_id == review_id,
            MhrMappingReviewRecord.decision == "pending",
        )
        .values(decision=decision)
    )
    if changed.rowcount != 1:
        raise MhrMappingReviewDecisionError("审核记录已被其他请求处理，请刷新后重试")

    latest_sequence = db.scalar(
        select(func.max(MhrMappingReviewEventRecord.event_sequence)).where(
            MhrMappingReviewEventRecord.review_id == review_id
        )
    ) or 0
    db.add(
        MhrMappingReviewEventRecord(
            event_id=str(uuid4()),
            review_id=review_id,
            event_sequence=latest_sequence + 1,
            event_type=decision,
            actor_user_id=reviewer_user_id,
            note=note.strip(),
        )
    )
    db.flush()
    db.refresh(review)
    return review
