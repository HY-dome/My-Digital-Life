"""肌肉参数验证独立审核；仅审核固定证据包，不构成临床或真实人体安全认证。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    LifeRecord,
    MuscleExperimentalDataFileRecord,
    MuscleExperimentalDatasetRecord,
    MuscleExperimentProtocolRecord,
    MuscleParameterValidationFileRecord,
    MuscleParameterValidationRecord,
    MuscleParameterValidationAuditEventRecord,
    MuscleProfileRecord,
    UserRecord,
)
from .mhr_review_permissions import (
    MhrReviewPermissionError,
    ensure_independent_reviewer,
    require_active_reviewer_grant,
)
from .muscle_experimental_data_files import (
    MuscleExperimentalDataFileError,
    MuscleExperimentalDataFileStore,
)
from .muscle_parameter_review import (
    muscle_parameter_evidence_sha256,
    muscle_parameter_evidence_snapshot,
)

MUSCLE_PARAMETER_VALIDATION_REVIEWER_SCOPE = "MUSCLE-PARAMETER-VALIDATION-v1"
_FILE_ROLE_MAP = {
    "raw_input": "raw_measurement",
    "processed_input": "processed_derivative",
    "protocol": "protocol",
    "calibration": "calibration",
    "analysis_code": "analysis_code",
    "dependency_lock": "metadata",
}
_REQUIRED_ROLES = {"raw_input", "analysis_code", "dependency_lock"}


class MuscleParameterValidationReviewError(ValueError):
    """肌肉参数验证独立审核、撤销或证据复核失败。"""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _canonical_digest(value: dict) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_validation_context(
    db: Session,
    *,
    entity_id: str,
    validation_id: str,
    reviewer_user_id: str,
    store: MuscleExperimentalDataFileStore,
    now: datetime,
):
    record = db.scalar(select(MuscleParameterValidationRecord).where(
        MuscleParameterValidationRecord.validation_id == validation_id,
        MuscleParameterValidationRecord.entity_id == entity_id,
    ).with_for_update())
    if record is None:
        raise MuscleParameterValidationReviewError("参数验证记录不存在", 404)

    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
    ).with_for_update())
    if life is None or life.owner_user_id is None or life.owner_user_id != record.validator_user_id:
        raise MuscleParameterValidationReviewError("Life 所有者与验证记录提交者不一致，不能进行独立验证审核", 409)

    try:
        ensure_independent_reviewer(record.validator_user_id, reviewer_user_id)
        require_active_reviewer_grant(
            db, reviewer_user_id, MUSCLE_PARAMETER_VALIDATION_REVIEWER_SCOPE, now,
        )
    except MhrReviewPermissionError as exc:
        raise MuscleParameterValidationReviewError(str(exc), 403) from exc

    reviewer = db.get(UserRecord, reviewer_user_id)
    if reviewer is None or not reviewer.is_active:
        raise MuscleParameterValidationReviewError("审核员账户不存在或已停用", 403)

    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == record.dataset_id,
        MuscleExperimentalDatasetRecord.entity_id == entity_id,
        MuscleExperimentalDatasetRecord.owner_user_id == record.validator_user_id,
    ).with_for_update())
    if dataset is None or dataset.status not in {"draft", "source_reviewed", "available"}:
        raise MuscleParameterValidationReviewError("数据集不存在、所有者不匹配或已受限/撤回", 409)

    protocol = db.scalar(select(MuscleExperimentProtocolRecord).where(
        MuscleExperimentProtocolRecord.protocol_id == record.protocol_id,
        MuscleExperimentProtocolRecord.dataset_id == record.dataset_id,
        MuscleExperimentProtocolRecord.entity_id == entity_id,
        MuscleExperimentProtocolRecord.created_by_user_id == record.validator_user_id,
    ).with_for_update())
    if protocol is None or protocol.status in {"restricted", "withdrawn"}:
        raise MuscleParameterValidationReviewError("实验协议不存在、所有者不匹配或已受限/撤回", 409)

    profile = db.scalar(select(MuscleProfileRecord).where(
        MuscleProfileRecord.muscle_id == record.muscle_id,
        MuscleProfileRecord.entity_id == entity_id,
    ).with_for_update())
    if profile is None:
        raise MuscleParameterValidationReviewError("肌肉参数配置不存在", 409)
    snapshot = muscle_parameter_evidence_snapshot(profile)
    snapshot_digest = muscle_parameter_evidence_sha256(snapshot)
    if snapshot_digest != record.parameter_snapshot_sha256:
        raise MuscleParameterValidationReviewError("当前肌肉参数已变化，登记时参数快照不再匹配", 409)

    links = db.scalars(select(MuscleParameterValidationFileRecord).where(
        MuscleParameterValidationFileRecord.validation_id == validation_id,
    ).order_by(MuscleParameterValidationFileRecord.evidence_role, MuscleParameterValidationFileRecord.file_id)).all()
    if not links:
        raise MuscleParameterValidationReviewError("验证记录没有证据文件关联", 422)

    files_manifest = []
    present_roles = set()
    for link in links:
        file_record = db.scalar(select(MuscleExperimentalDataFileRecord).where(
            MuscleExperimentalDataFileRecord.file_id == link.file_id,
            MuscleExperimentalDataFileRecord.dataset_id == record.dataset_id,
            MuscleExperimentalDataFileRecord.status == "active",
        ).with_for_update())
        if file_record is None or _FILE_ROLE_MAP.get(link.evidence_role) != file_record.file_role:
            raise MuscleParameterValidationReviewError("证据文件不存在、已失效或文件角色不匹配", 409)
        if link.evidence_role == "analysis_code" and file_record.processing_code_commit != record.analysis_code_commit:
            raise MuscleParameterValidationReviewError("分析代码 Git commit 与验证记录不匹配", 409)
        if link.evidence_role == "dependency_lock" and file_record.sha256 != record.dependency_lock_sha256:
            raise MuscleParameterValidationReviewError("依赖锁文件摘要与验证记录不匹配", 409)
        try:
            store.read_verified(file_record.storage_key, file_record.sha256, file_record.byte_length)
        except MuscleExperimentalDataFileError as exc:
            raise MuscleParameterValidationReviewError(
                f"{link.evidence_role} 证据文件回读校验失败", 409,
            ) from exc
        present_roles.add(link.evidence_role)
        files_manifest.append({
            "file_id": file_record.file_id,
            "evidence_role": link.evidence_role,
            "file_role": file_record.file_role,
            "sha256": file_record.sha256,
            "byte_length": file_record.byte_length,
            "processing_code_commit": file_record.processing_code_commit,
        })
    if not _REQUIRED_ROLES.issubset(present_roles):
        raise MuscleParameterValidationReviewError("缺少原始输入、分析代码或依赖锁文件证据", 422)

    evidence_manifest = {
        "validation_id": record.validation_id,
        "entity_id": record.entity_id,
        "dataset_id": dataset.dataset_id,
        "dataset_status": dataset.status,
        "protocol_id": protocol.protocol_id,
        "protocol_status": protocol.status,
        "muscle_id": record.muscle_id,
        "parameter_snapshot_sha256": snapshot_digest,
        "analysis_code_commit": record.analysis_code_commit,
        "dependency_lock_sha256": record.dependency_lock_sha256,
        "split_rule": record.split_rule_json,
        "target_metrics": record.target_metrics_json,
        "statistics": record.statistics_json,
        "uncertainty": record.uncertainty_json,
        "acceptance_thresholds": record.acceptance_thresholds_json,
        "scope": record.scope_json,
        "files": files_manifest,
    }
    return record, dataset, protocol, evidence_manifest, _canonical_digest(evidence_manifest)


def decide_muscle_parameter_validation(
    db: Session,
    *,
    entity_id: str,
    validation_id: str,
    reviewer_user_id: str,
    decision: str,
    reason: str,
    reviewer_attestation: str,
    store: MuscleExperimentalDataFileStore,
    now: datetime | None = None,
) -> tuple[MuscleParameterValidationRecord, MuscleParameterValidationAuditEventRecord]:
    if decision not in {"passed_for_scope", "insufficient_data", "failed"}:
        raise MuscleParameterValidationReviewError("审核决定只能是 passed_for_scope、insufficient_data 或 failed")
    if not isinstance(reason, str) or not 8 <= len(reason.strip()) <= 2000:
        raise MuscleParameterValidationReviewError("审核理由必须为 8 至 2000 字符")
    if not isinstance(reviewer_attestation, str) or not 100 <= len(reviewer_attestation.strip()) <= 4000:
        raise MuscleParameterValidationReviewError("独立审核声明必须为 100 至 4000 字符")
    current_time = _utc(now or datetime.now(timezone.utc))
    record, dataset, protocol, evidence_manifest, evidence_digest = _load_validation_context(
        db, entity_id=entity_id, validation_id=validation_id,
        reviewer_user_id=reviewer_user_id, store=store, now=current_time,
    )
    if record.status != "not_evaluated" or record.reviewer_user_id is not None:
        raise MuscleParameterValidationReviewError("该验证记录已审核或不再处于待审核状态", 409)
    if decision == "passed_for_scope" and (
        dataset.status != "available" or protocol.status != "reviewed"
    ):
        raise MuscleParameterValidationReviewError(
            "只有已发布可用的数据集与已审核实验协议，才允许通过限定范围审核", 409,
        )

    record.reviewer_user_id = reviewer_user_id
    record.status = decision
    record.decision_reason = reason.strip()
    record.reviewed_at = current_time
    event = MuscleParameterValidationAuditEventRecord(
        event_id=str(uuid4()),
        validation_id=validation_id,
        actor_user_id=reviewer_user_id,
        event_type="decision",
        from_status="not_evaluated",
        to_status=decision,
        reason=reason.strip(),
        evidence_manifest_sha256=evidence_digest,
        details_json={
            "review_scope": "independent_human_evidence_review_only",
            "reviewer_attestation": reviewer_attestation.strip(),
            "evidence_manifest": evidence_manifest,
            "scientific_validation_claim": False,
            "clinical_or_real_world_clearance": False,
        },
        created_at=current_time,
    )
    db.add(event)
    db.flush()
    return record, event


def revoke_muscle_parameter_validation(
    db: Session,
    *,
    entity_id: str,
    validation_id: str,
    reviewer_user_id: str,
    reason: str,
    now: datetime | None = None,
) -> tuple[MuscleParameterValidationRecord, MuscleParameterValidationAuditEventRecord]:
    if not isinstance(reason, str) or not 8 <= len(reason.strip()) <= 2000:
        raise MuscleParameterValidationReviewError("撤销理由必须为 8 至 2000 字符")
    current_time = _utc(now or datetime.now(timezone.utc))
    record = db.scalar(select(MuscleParameterValidationRecord).where(
        MuscleParameterValidationRecord.validation_id == validation_id,
        MuscleParameterValidationRecord.entity_id == entity_id,
    ).with_for_update())
    if record is None:
        raise MuscleParameterValidationReviewError("参数验证记录不存在", 404)
    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
    ).with_for_update())
    if life is None or life.owner_user_id is None or life.owner_user_id != record.validator_user_id:
        raise MuscleParameterValidationReviewError("Life 所有者与验证记录提交者不一致，不能撤销审核结果", 409)
    try:
        ensure_independent_reviewer(record.validator_user_id, reviewer_user_id)
        require_active_reviewer_grant(
            db, reviewer_user_id, MUSCLE_PARAMETER_VALIDATION_REVIEWER_SCOPE, current_time,
        )
    except MhrReviewPermissionError as exc:
        raise MuscleParameterValidationReviewError(str(exc), 403) from exc
    if record.status in {"superseded", "revoked", "not_evaluated"}:
        raise MuscleParameterValidationReviewError("该记录当前状态不能撤销", 409)

    previous = record.status
    record.status = "revoked"
    record.decision_reason = reason.strip()
    recorded_manifest = {
        "validation_id": record.validation_id,
        "entity_id": record.entity_id,
        "dataset_id": record.dataset_id,
        "protocol_id": record.protocol_id,
        "muscle_id": record.muscle_id,
        "parameter_snapshot_sha256": record.parameter_snapshot_sha256,
        "analysis_code_commit": record.analysis_code_commit,
        "dependency_lock_sha256": record.dependency_lock_sha256,
        "previous_status": previous,
        "evidence_recheck_performed": False,
    }
    evidence_digest = _canonical_digest(recorded_manifest)
    event = MuscleParameterValidationAuditEventRecord(
        event_id=str(uuid4()),
        validation_id=validation_id,
        actor_user_id=reviewer_user_id,
        event_type="revoked",
        from_status=previous,
        to_status="revoked",
        reason=reason.strip(),
        evidence_manifest_sha256=evidence_digest,
        details_json={
            "review_scope": "independent_human_evidence_review_only",
            "recorded_evidence_manifest": recorded_manifest,
            "evidence_recheck_performed": False,
            "scientific_validation_claim": False,
            "clinical_or_real_world_clearance": False,
        },
        created_at=current_time,
    )
    db.add(event)
    db.flush()
    return record, event
