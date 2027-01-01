"""肌肉参数独立来源审阅服务的权限、快照与撤销测试。"""
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.ai.muscle_parameter_calibration import (
    CALIBRATION_REVIEWER_SCOPE, MuscleCalibrationReviewError,
    create_muscle_calibration_review, find_active_muscle_calibration,
    revoke_muscle_calibration_review,
)
from app.ai.muscle_parameter_review import muscle_parameter_evidence_sha256, muscle_parameter_evidence_snapshot
from app.models import (
    LifeRecord, MhrReviewerGrantRecord, MuscleParameterCalibrationRecord,
    MuscleParameterReviewRecord, MuscleProfileRecord, UserRecord,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([
            UserRecord(user_id="owner", username="owner", password_hash="x", is_active=True),
            UserRecord(user_id="reviewer", username="reviewer", password_hash="x", is_active=True),
        ])
        session.add(LifeRecord(entity_id="life", owner_user_id="owner"))
        session.add(MhrReviewerGrantRecord(
            grant_id="grant", user_id="reviewer", model_family=CALIBRATION_REVIEWER_SCOPE,
            granted_by="owner", grant_reason="test grant",
        ))
        profile = MuscleProfileRecord(
            muscle_id="muscle", rig_id="rig", entity_id="life", name="biceps",
            origin_joint="shoulder", insertion_joint="elbow", target_joint="elbow",
            torque_axis_xyz=[1, 0, 0], origin_offset_m=[0, 0, 0],
            insertion_offset_m=[0, 0, 0], via_points=[], joint_contributions=[],
            max_isometric_force_n=100, optimal_fiber_length_m=0.12,
            tendon_slack_length_m=0.2, pennation_angle_rad=0.1, moment_arm_m=0.04,
            moment_arm_mode="fixed", activation_tau_s=0.03,
            parameter_source_type="literature", parameter_source_name="Study",
            parameter_source_version="v1", parameter_source_locator="doi:10.1234/test",
            parameter_source_license="CC-BY-4.0", parameter_source_sha256="a" * 64,
            calibration_status="pending_review",
        )
        session.add(profile)
        session.flush()
        digest = muscle_parameter_evidence_sha256(muscle_parameter_evidence_snapshot(profile))
        session.add(MuscleParameterReviewRecord(
            review_id="owner-review", muscle_id="muscle", entity_id="life",
            reviewer_user_id="owner", idempotency_key="owner-screen-0001",
            evidence_sha256=digest, parameter_snapshot=muscle_parameter_evidence_snapshot(profile),
            decision="accept_for_external_validation", review_scope="owner_screening_only",
            note="Owner screening accepted",
        ))
        session.commit()
        yield session, profile
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _create(db, **overrides):
    session, profile = db
    values = dict(
        entity_id="life", muscle_id="muscle", reviewer_user_id="reviewer",
        decision="approved", evidence_sha256="a" * 64,
        idempotency_key="independent-review-0001",
        reviewer_attestation=("I independently reviewed the cited source and checked the listed parameter values "
                              "against the cited version and license. This is a source review only."),
        note="Independent source provenance review",
    )
    values.update(overrides)
    return create_muscle_calibration_review(session, **values)


def test_independent_source_review_requires_scoped_grant_and_owner_screening(db):
    record = _create(db)
    assert record.validation_level == "source_review_only"
    assert record.review_scope == "independent_source_review_only"
    assert record.parameter_snapshot_sha256 == db[0].scalar(
        __import__("sqlalchemy").select(MuscleParameterReviewRecord.evidence_sha256)
    )
    assert db[1].calibration_status == "pending_review"


def test_owner_cannot_independently_review_own_muscle_parameters(db):
    with pytest.raises(MuscleCalibrationReviewError, match="不能审批自己的映射"):
        _create(db, reviewer_user_id="owner")


def test_reviewer_without_calibration_scope_is_rejected(db):
    session, _profile = db
    grant = session.query(MhrReviewerGrantRecord).filter_by(grant_id="grant").one()
    grant.model_family = "MHR v1.2.2"
    session.commit()
    with pytest.raises(MuscleCalibrationReviewError, match="审核员授权"):
        _create(db)


def test_changed_parameter_snapshot_invalidates_active_source_review(db):
    session, profile = db
    record = _create(db)
    session.commit()
    assert find_active_muscle_calibration(session, profile) == record
    profile.max_isometric_force_n = 110
    session.flush()
    assert find_active_muscle_calibration(session, profile) is None


def test_revoked_source_review_is_not_active(db):
    session, _profile = db
    record = _create(db)
    session.flush()
    revoked = revoke_muscle_calibration_review(
        session, entity_id="life", muscle_id="muscle",
        calibration_id=record.calibration_id, reviewer_user_id="reviewer",
        reason="Evidence source was superseded",
    )
    assert revoked.status == "revoked"
    assert find_active_muscle_calibration(session, session.get(MuscleProfileRecord, "muscle")) is None


def test_idempotency_key_cannot_be_reused_for_different_attestation(db):
    _create(db)
    with pytest.raises(MuscleCalibrationReviewError, match="幂等键"):
        _create(db, reviewer_attestation="x" * 120)
