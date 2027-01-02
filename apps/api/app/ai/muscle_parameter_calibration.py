"""肌肉参数独立来源审阅；仅记录来源审阅，不授予生物力学验证状态。"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    LifeRecord, MuscleParameterCalibrationRecord, MuscleParameterReviewRecord,
    MuscleProfileRecord,
)
from .mhr_review_permissions import (
    MhrReviewPermissionError, ensure_independent_reviewer, require_active_reviewer_grant,
)
from .muscle_parameter_review import (
    muscle_parameter_evidence_sha256, muscle_parameter_evidence_snapshot,
)

CALIBRATION_REVIEWER_SCOPE = "MUSCLE-PARAMETER-CALIBRATION-v1"
CALIBRATION_REVIEW_SCOPE = "independent_source_review_only"
CALIBRATION_VALIDATION_LEVEL = "source_review_only"
_SHA256 = re.compile(r"^[a-f0-9]{64}$")


class MuscleCalibrationReviewError(ValueError):
    """肌肉参数来源审阅不满足身份、证据或状态要求."""


def _evidence_manifest(profile: MuscleProfileRecord) -> dict:
    fields = {
        "source_type": profile.parameter_source_type,
        "source_name": profile.parameter_source_name,
        "source_version": profile.parameter_source_version,
        "source_locator": profile.parameter_source_locator,
        "source_license": profile.parameter_source_license,
        "source_sha256": profile.parameter_source_sha256,
    }
    if profile.parameter_source_type not in {"literature", "measured"}:
        raise MuscleCalibrationReviewError("肌肉参数来源必须是 literature 或 measured")
    if any(not isinstance(value, str) or not value.strip() for value in fields.values()):
        raise MuscleCalibrationReviewError("独立来源审阅要求来源名称、版本、定位、许可和摘要完整")
    if not _SHA256.fullmatch(profile.parameter_source_sha256.lower()):
        raise MuscleCalibrationReviewError("肌肉参数来源摘要必须是 64 位 SHA-256")
    return fields


def create_muscle_calibration_review(
    db: Session, *, entity_id: str, muscle_id: str, reviewer_user_id: str,
    decision: str, evidence_sha256: str, idempotency_key: str,
    reviewer_attestation: str, note: str,
) -> MuscleParameterCalibrationRecord:
    if decision not in {"approved", "rejected"}:
        raise MuscleCalibrationReviewError("来源审阅决定只能是 approved 或 rejected")
    if not isinstance(reviewer_attestation, str) or len(reviewer_attestation.strip()) < 100 or len(reviewer_attestation) > 4000:
        raise MuscleCalibrationReviewError("独立审阅声明必须为 100 至 4000 字符")
    if not isinstance(note, str) or not 8 <= len(note.strip()) <= 2000:
        raise MuscleCalibrationReviewError("审阅说明必须为 8 至 2000 字符")
    if not isinstance(idempotency_key, str) or not 12 <= len(idempotency_key) <= 96:
        raise MuscleCalibrationReviewError("幂等键长度无效")
    life = db.scalar(select(LifeRecord).where(LifeRecord.entity_id == entity_id).with_for_update())
    if life is None or life.owner_user_id is None:
        raise MuscleCalibrationReviewError("生命不存在明确所有者，不能进行独立参数审阅")
    try:
        ensure_independent_reviewer(life.owner_user_id, reviewer_user_id)
        require_active_reviewer_grant(db, reviewer_user_id, CALIBRATION_REVIEWER_SCOPE)
    except MhrReviewPermissionError as exc:
        raise MuscleCalibrationReviewError(str(exc)) from exc
    profile = db.scalar(select(MuscleProfileRecord).where(
        MuscleProfileRecord.entity_id == entity_id,
        MuscleProfileRecord.muscle_id == muscle_id,
    ).with_for_update())
    if profile is None:
        raise MuscleCalibrationReviewError("肌肉参数档案不存在")
    snapshot = muscle_parameter_evidence_snapshot(profile)
    snapshot_digest = muscle_parameter_evidence_sha256(snapshot)
    if evidence_sha256.lower() != profile.parameter_source_sha256.lower():
        raise MuscleCalibrationReviewError("来源证据摘要与当前肌肉参数来源不一致")
    manifest = _evidence_manifest(profile)
    owner_screening = db.scalar(select(MuscleParameterReviewRecord).where(
        MuscleParameterReviewRecord.entity_id == entity_id,
        MuscleParameterReviewRecord.muscle_id == muscle_id,
        MuscleParameterReviewRecord.decision == "accept_for_external_validation",
        MuscleParameterReviewRecord.evidence_sha256 == snapshot_digest,
        MuscleParameterReviewRecord.reviewer_user_id == life.owner_user_id,
    ).order_by(MuscleParameterReviewRecord.created_at.desc()))
    if owner_screening is None:
        raise MuscleCalibrationReviewError("必须先完成与当前参数快照匹配的所有者初筛")
    existing = db.scalar(select(MuscleParameterCalibrationRecord).where(
        MuscleParameterCalibrationRecord.muscle_id == muscle_id,
        MuscleParameterCalibrationRecord.idempotency_key == idempotency_key,
    ))
    if existing is not None:
        if (
            existing.entity_id != entity_id
            or existing.reviewer_user_id != reviewer_user_id
            or existing.parameter_snapshot_sha256 != snapshot_digest
            or existing.evidence_sha256 != evidence_sha256.lower()
            or existing.decision != decision
            or existing.reviewer_attestation != reviewer_attestation.strip()
            or existing.note != note.strip()
        ):
            raise MuscleCalibrationReviewError("幂等键已用于不同的肌肉参数审阅")
        return existing
    if decision == "approved":
        active = db.scalar(select(MuscleParameterCalibrationRecord).where(
            MuscleParameterCalibrationRecord.entity_id == entity_id,
            MuscleParameterCalibrationRecord.muscle_id == muscle_id,
            MuscleParameterCalibrationRecord.parameter_snapshot_sha256 == snapshot_digest,
            MuscleParameterCalibrationRecord.decision == "approved",
            MuscleParameterCalibrationRecord.status == "active",
        ))
        if active is not None:
            raise MuscleCalibrationReviewError("当前参数快照已有有效的独立来源审阅记录")
    record = MuscleParameterCalibrationRecord(
        calibration_id=str(uuid4()), muscle_id=muscle_id, entity_id=entity_id,
        reviewer_user_id=reviewer_user_id, idempotency_key=idempotency_key,
        parameter_snapshot=snapshot, parameter_snapshot_sha256=snapshot_digest,
        evidence_manifest=manifest, evidence_sha256=evidence_sha256.lower(),
        reviewer_attestation=reviewer_attestation.strip(), decision=decision,
        status="active", validation_level=CALIBRATION_VALIDATION_LEVEL,
        review_scope=CALIBRATION_REVIEW_SCOPE, note=note.strip(),
    )
    db.add(record)
    db.flush()
    return record


def find_active_muscle_calibration(
    db: Session, profile: MuscleProfileRecord,
) -> MuscleParameterCalibrationRecord | None:
    try:
        snapshot_digest = muscle_parameter_evidence_sha256(muscle_parameter_evidence_snapshot(profile))
        manifest = _evidence_manifest(profile)
    except (MuscleCalibrationReviewError, AttributeError, TypeError, ValueError):
        return None
    records = db.scalars(select(MuscleParameterCalibrationRecord).where(
        MuscleParameterCalibrationRecord.entity_id == profile.entity_id,
        MuscleParameterCalibrationRecord.muscle_id == profile.muscle_id,
        MuscleParameterCalibrationRecord.decision == "approved",
        MuscleParameterCalibrationRecord.status == "active",
        MuscleParameterCalibrationRecord.parameter_snapshot_sha256 == snapshot_digest,
        MuscleParameterCalibrationRecord.evidence_sha256 == profile.parameter_source_sha256.lower(),
    ).order_by(MuscleParameterCalibrationRecord.created_at.desc())).all()
    return next((record for record in records if record.evidence_manifest == manifest), None)


def revoke_muscle_calibration_review(
    db: Session, *, entity_id: str, muscle_id: str, calibration_id: str,
    reviewer_user_id: str, reason: str,
) -> MuscleParameterCalibrationRecord:
    if not isinstance(reason, str) or not 8 <= len(reason.strip()) <= 2000:
        raise MuscleCalibrationReviewError("撤销原因必须为 8 至 2000 字符")
    life = db.scalar(select(LifeRecord).where(LifeRecord.entity_id == entity_id).with_for_update())
    if life is None or life.owner_user_id is None:
        raise MuscleCalibrationReviewError("生命不存在明确所有者")
    try:
        ensure_independent_reviewer(life.owner_user_id, reviewer_user_id)
        require_active_reviewer_grant(db, reviewer_user_id, CALIBRATION_REVIEWER_SCOPE)
    except MhrReviewPermissionError as exc:
        raise MuscleCalibrationReviewError(str(exc)) from exc
    record = db.scalar(select(MuscleParameterCalibrationRecord).where(
        MuscleParameterCalibrationRecord.calibration_id == calibration_id,
        MuscleParameterCalibrationRecord.entity_id == entity_id,
        MuscleParameterCalibrationRecord.muscle_id == muscle_id,
    ).with_for_update())
    if record is None:
        raise MuscleCalibrationReviewError("独立来源审阅记录不存在")
    if record.decision != "approved" or record.status != "active":
        raise MuscleCalibrationReviewError("只有有效的 approved 来源审阅记录可以撤销")
    record.status = "revoked"
    record.revoked_at = datetime.now(timezone.utc)
    record.revoked_by = reviewer_user_id
    record.revocation_reason = reason.strip()
    db.flush()
    return record
