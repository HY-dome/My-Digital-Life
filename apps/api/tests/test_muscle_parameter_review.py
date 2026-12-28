"""肌肉参数审核快照完整性与安全边界测试。"""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.ai.auth import current_user_id
from app.ai.muscle_parameter_review import (
    muscle_parameter_evidence_sha256,
    muscle_parameter_evidence_snapshot,
)
from app.models import MuscleParameterReviewRecord
from app.main import app

client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def profile(**overrides):
    values = {
        "muscle_id": "m-1", "rig_id": "r-1", "entity_id": "e-1",
        "name": "biceps", "origin_joint": "shoulder", "insertion_joint": "elbow",
        "target_joint": "elbow", "torque_axis_xyz": [1.0, 0.0, 0.0],
        "origin_offset_m": [0.0, 0.1, 0.0], "insertion_offset_m": [0.0, 0.2, 0.0],
        "via_points": [], "joint_contributions": [],
        "max_isometric_force_n": 100.0, "optimal_fiber_length_m": 0.12,
        "tendon_slack_length_m": 0.2, "pennation_angle_rad": 0.1,
        "moment_arm_m": 0.04, "moment_arm_mode": "fixed", "activation_tau_s": 0.03,
        "parameter_source_type": "literature", "parameter_source_name": "source",
        "parameter_source_version": "v1", "parameter_source_locator": "doi:10.0000/x",
        "parameter_source_license": "CC-BY-4.0", "parameter_source_sha256": "a" * 64,
        "calibration_status": "not_calibrated",
        "created_at": datetime(2026, 12, 28, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_parameter_snapshot_hash_is_stable_and_changes_with_any_mechanical_parameter():
    original = muscle_parameter_evidence_snapshot(profile())
    digest = muscle_parameter_evidence_sha256(original)
    assert len(digest) == 64
    assert muscle_parameter_evidence_sha256(dict(reversed(list(original.items())))) == digest
    for field, changed in [
        ("max_isometric_force_n", 101.0),
        ("torque_axis_xyz", [0.0, 1.0, 0.0]),
        ("origin_offset_m", [0.0, 0.11, 0.0]),
        ("insertion_offset_m", [0.0, 0.21, 0.0]),
        ("via_points", [[0.1, 0.2, 0.3]]),
        ("joint_contributions", [{"joint": "wrist", "weight": 0.5}]),
        ("activation_tau_s", 0.04),
        ("parameter_source_locator", "doi:10.0000/changed"),
    ]:
        changed_snapshot = muscle_parameter_evidence_snapshot(profile(**{field: changed}))
        assert muscle_parameter_evidence_sha256(changed_snapshot) != digest, field


def test_muscle_parameter_review_endpoint_requires_authenticated_owner():
    token = current_user_id.set(None)
    try:
        response = client.post(
            "/api/v1/life/not-owned/muscle-profiles/muscle-1/review-events",
            json={
                "decision": "accept_for_external_validation",
                "evidence_sha256": "a" * 64,
                "idempotency_key": "review-test-0001",
                "note": "Reviewed source evidence",
            },
        )
    finally:
        current_user_id.reset(token)
    assert response.status_code == 403


def test_review_audit_model_is_append_only_by_contract_and_scoped():
    assert MuscleParameterReviewRecord.__tablename__ == "muscle_parameter_review_events"
    assert "uq_muscle_review_idempotency" in {
        constraint.name for constraint in MuscleParameterReviewRecord.__table__.constraints
    }
    assert "ck_muscle_review_scope" in {
        constraint.name for constraint in MuscleParameterReviewRecord.__table__.constraints
    }
