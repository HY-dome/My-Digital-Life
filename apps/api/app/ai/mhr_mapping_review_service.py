"""MHR 映射审核提交服务；只创建待审核版本，不授予动作执行权限。"""
import hashlib
import json
import re
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .mhr_mapping_document_schema import MhrMappingDocumentValidationError, validate_mhr_mapping_review_document
from .mhr_trusted_assets import MhrTrustedAssetError, MhrTrustedAssetStore, read_active_trusted_asset

from ..models import (
    LifeRecord,
    MhrMappingReviewEventRecord,
    MhrMappingReviewRecord,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ASSET_BINDINGS = (
    ("source_model_asset_id", "source_model", "source_model_sha256"),
    ("reference_pose_asset_id", "reference_pose", "source_reference_pose_sha256"),
    ("target_rig_asset_id", "target_rig", "target_rig_sha256"),
    ("metadata_asset_id", "metadata", None),
)


class MhrMappingReviewSubmissionError(Exception):
    """映射审核提交不满足数据、权限或版本约束。"""


def _require_sha256(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise MhrMappingReviewSubmissionError(f"{field} 必须是 64 位小写 SHA-256")
    return value


def _trusted_asset_store(db: Session, supplied: MhrTrustedAssetStore | None) -> MhrTrustedAssetStore:
    store = supplied or db.info.get("mhr_trusted_asset_store")
    if store is None:
        raise MhrMappingReviewSubmissionError("可信资产存储未配置")
    return store


def _load_submission_assets(db: Session, store: MhrTrustedAssetStore, *, entity_id: str,
                            asset_ids: dict[str, str]) -> dict[str, object]:
    records = {}
    for field, kind, _digest_field in _ASSET_BINDINGS:
        asset_id = asset_ids.get(field)
        if not isinstance(asset_id, str) or not asset_id:
            raise MhrMappingReviewSubmissionError(f"{field} 必须提供")
        try:
            record, _content = read_active_trusted_asset(
                db, store, asset_id=asset_id, entity_id=entity_id, asset_kind=kind
            )
        except MhrTrustedAssetError as exc:
            raise MhrMappingReviewSubmissionError(f"{field} 可信资产校验失败：{exc}") from exc
        records[field] = record
    return records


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
    source_model_asset_id: str,
    reference_pose_asset_id: str,
    target_rig_asset_id: str,
    metadata_asset_id: str,
    asset_store: MhrTrustedAssetStore | None = None,
) -> MhrMappingReviewRecord:
    """校验Life所有权、四类活动可信资产及其文件摘要，再创建不可变审核版本。"""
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

    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
        LifeRecord.owner_user_id == submitter_user_id,
    ).with_for_update())
    if life is None:
        raise MhrMappingReviewSubmissionError("数字人实体不存在或不属于当前用户")

    try:
        document = validate_mhr_mapping_review_document(mapping_document_json)
    except MhrMappingDocumentValidationError as exc:
        raise MhrMappingReviewSubmissionError(str(exc)) from exc

    actual_document_sha = hashlib.sha256(mapping_document_json.encode("utf-8")).hexdigest()
    supplied_document_sha = _require_sha256(mapping_document_sha256, "mapping_document_sha256")
    if actual_document_sha != supplied_document_sha:
        raise MhrMappingReviewSubmissionError("映射文档 SHA-256 与原始内容不一致")

    source_model_sha256 = _require_sha256(source_model_sha256, "source_model_sha256")
    source_reference_pose_sha256 = _require_sha256(source_reference_pose_sha256, "source_reference_pose_sha256")
    target_rig_sha256 = _require_sha256(target_rig_sha256, "target_rig_sha256")

    store = _trusted_asset_store(db, asset_store)
    records = _load_submission_assets(db, store, entity_id=entity_id, asset_ids={
        "source_model_asset_id": source_model_asset_id,
        "reference_pose_asset_id": reference_pose_asset_id,
        "target_rig_asset_id": target_rig_asset_id,
        "metadata_asset_id": metadata_asset_id,
    })
    expected = {
        "source_model_sha256": records["source_model_asset_id"].sha256,
        "source_reference_pose_sha256": records["reference_pose_asset_id"].sha256,
        "target_rig_sha256": records["target_rig_asset_id"].sha256,
    }
    supplied = {
        "source_model_sha256": source_model_sha256,
        "source_reference_pose_sha256": source_reference_pose_sha256,
        "target_rig_sha256": target_rig_sha256,
    }
    if supplied != expected:
        raise MhrMappingReviewSubmissionError("审核请求中的模型、参考姿态或目标 Rig 摘要与可信资产不匹配")
    if document["source_model"].get("sha256") != records["source_model_asset_id"].sha256:
        raise MhrMappingReviewSubmissionError("映射文档 source_model.sha256 与可信源模型资产不匹配")
    provenance = document.get("provenance")
    provenance_bindings = {
        "mujoco_trajectory_sha256": records["reference_pose_asset_id"].sha256,
        "mhr_rest_rig_sha256": records["target_rig_asset_id"].sha256,
        "mhr_export_report_sha256": records["metadata_asset_id"].sha256,
    }
    if not isinstance(provenance, dict) or any(
        provenance.get(field) != digest for field, digest in provenance_bindings.items()
    ):
        raise MhrMappingReviewSubmissionError(
            "映射文档 provenance 中的轨迹、MHR Rest Rig 或导出报告摘要与对应可信资产不匹配"
        )

    latest_revision = db.scalar(select(func.max(MhrMappingReviewRecord.document_revision)).where(
        MhrMappingReviewRecord.entity_id == entity_id,
        MhrMappingReviewRecord.model_family == model_family,
    )) or 0
    revision = latest_revision + 1
    review_id = str(uuid4())
    review = MhrMappingReviewRecord(
        review_id=review_id, entity_id=entity_id, model_family=model_family,
        document_revision=revision, decision="pending",
        mapping_document_json=mapping_document_json,
        mapping_document_sha256=actual_document_sha,
        source_model_sha256=source_model_sha256,
        source_reference_pose_sha256=source_reference_pose_sha256,
        target_rig_sha256=target_rig_sha256,
        metadata_revision=metadata_revision,
        source_model_asset_id=source_model_asset_id,
        reference_pose_asset_id=reference_pose_asset_id,
        target_rig_asset_id=target_rig_asset_id,
        metadata_asset_id=metadata_asset_id,
        submitted_by=submitter_user_id,
    )
    db.add(review)
    db.flush()
    db.add(MhrMappingReviewEventRecord(
        event_id=str(uuid4()), review_id=review_id, event_sequence=1,
        event_type="submitted", actor_user_id=submitter_user_id,
        note="映射审核文档及四类可信资产已绑定，等待独立审核员审核",
    ))
    db.flush()
    return review
