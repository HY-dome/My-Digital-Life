"""MHR 映射审核决定服务；批准后签发映射审核凭证，但不授予动作执行权限。"""
import hashlib
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..models import LifeRecord, MhrMappingReviewEventRecord, MhrMappingReviewRecord
from .mhr_mapping_document_schema import MhrMappingDocumentValidationError, validate_mhr_mapping_review_document
from .mhr_trusted_assets import MhrTrustedAssetError, MhrTrustedAssetStore, read_active_trusted_asset
from .mhr_review_credentials import MhrReviewCredentialError, MhrReviewCredentialKeyring, issue_review_credential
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


def _trusted_asset_store(db: Session, supplied: MhrTrustedAssetStore | None) -> MhrTrustedAssetStore:
    store = supplied or db.info.get("mhr_trusted_asset_store")
    if store is None:
        raise MhrMappingReviewDecisionError("可信资产存储未配置", status_code=422)
    return store


def _verify_review_assets(db: Session, store: MhrTrustedAssetStore, review: MhrMappingReviewRecord) -> dict[str, object]:
    verified = {}
    bindings = (
        (review.source_model_asset_id, "source_model", review.source_model_sha256),
        (review.reference_pose_asset_id, "reference_pose", review.source_reference_pose_sha256),
        (review.target_rig_asset_id, "target_rig", review.target_rig_sha256),
        (review.metadata_asset_id, "metadata", None),
    )
    for asset_id, kind, expected_digest in bindings:
        if not asset_id:
            raise MhrMappingReviewDecisionError("历史审核记录缺少可信资产绑定，禁止批准", status_code=422)
        try:
            record, _content = read_active_trusted_asset(
                db, store, asset_id=asset_id, entity_id=review.entity_id, asset_kind=kind
            )
        except MhrTrustedAssetError as exc:
            raise MhrMappingReviewDecisionError(f"{kind} 可信资产复核失败：{exc}", status_code=422) from exc
        if expected_digest is not None and record.sha256 != expected_digest:
            raise MhrMappingReviewDecisionError(f"{kind} 可信资产摘要与审核记录不一致", status_code=422)
        verified[kind] = record
    return verified


def decide_mapping_review(
    db: Session,
    *,
    review_id: str,
    entity_id: str,
    reviewer_user_id: str,
    decision: str,
    note: str,
    asset_store: MhrTrustedAssetStore | None = None,
    credential_keyring: MhrReviewCredentialKeyring | None = None,
) -> MhrMappingReviewRecord:
    """独立审核员作出一次性决定；批准时重新读取并验证四类可信资产。"""
    if decision not in {"approved", "rejected"}:
        raise MhrMappingReviewDecisionError("审核决定只能是 approved 或 rejected")
    if not isinstance(note, str) or not note.strip() or len(note) > 2000:
        raise MhrMappingReviewDecisionError("审核说明必须填写，且不得超过 2000 字符", status_code=422)
    review = db.scalar(select(MhrMappingReviewRecord).where(
        MhrMappingReviewRecord.review_id == review_id,
        MhrMappingReviewRecord.entity_id == entity_id,
    ).with_for_update())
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
        # Serialize approval with trusted-asset replacement, which locks the same Life row.
        life = db.scalar(select(LifeRecord).where(LifeRecord.entity_id == review.entity_id).with_for_update())
        if life is None:
            raise MhrMappingReviewDecisionError("映射审核对应的 Life 不存在", status_code=422)
        verified_assets = _verify_review_assets(db, _trusted_asset_store(db, asset_store), review)
        provenance = document.get("provenance")
        provenance_bindings = {
            "mujoco_trajectory_sha256": verified_assets["reference_pose"].sha256,
            "mhr_rest_rig_sha256": verified_assets["target_rig"].sha256,
            "mhr_export_report_sha256": verified_assets["metadata"].sha256,
        }
        if not isinstance(provenance, dict) or any(
            provenance.get(field) != digest for field, digest in provenance_bindings.items()
        ):
            raise MhrMappingReviewDecisionError(
                "映射文档 provenance 与参考轨迹、MHR Rest Rig 或导出报告可信资产不匹配",
                status_code=422,
            )
        mappings = document.get("mappings", [])
        if not mappings:
            raise MhrMappingReviewDecisionError("没有任何映射记录，不能批准", status_code=422)
        for index, mapping in enumerate(mappings):
            evidence = mapping.get("evidence", {})
            if evidence.get("status") != "verified" or mapping.get("validationStatus") != "passed":
                raise MhrMappingReviewDecisionError(
                    f"映射 {index} 尚未具备 verified 来源证据和 passed 验证状态", status_code=422
                )

    changed = db.execute(update(MhrMappingReviewRecord).where(
        MhrMappingReviewRecord.review_id == review_id,
        MhrMappingReviewRecord.decision == "pending",
    ).values(decision=decision))
    if changed.rowcount != 1:
        raise MhrMappingReviewDecisionError("审核记录已被其他请求处理，请刷新后重试")
    review.decision = decision\n    latest_sequence = db.scalar(select(func.max(MhrMappingReviewEventRecord.event_sequence)).where(
        MhrMappingReviewEventRecord.review_id == review_id
    )) or 0
    db.add(MhrMappingReviewEventRecord(
        event_id=str(uuid4()), review_id=review_id,
        event_sequence=latest_sequence + 1, event_type=decision,
        actor_user_id=reviewer_user_id, note=note.strip(),
    ))
    db.flush()
    if decision == "approved":
        keyring = credential_keyring or db.info.get("mhr_review_credential_keyring")
        if keyring is None:
            raise MhrMappingReviewDecisionError("MHR 审核凭证签名密钥未配置，拒绝批准", status_code=503)
        try:
            issue_review_credential(db, review=review, verified_assets=verified_assets, keyring=keyring)
        except MhrReviewCredentialError as exc:
            raise MhrMappingReviewDecisionError(f"审核凭证签发失败：{exc}", status_code=503) from exc
    db.refresh(review)
    return review
