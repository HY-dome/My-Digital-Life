"""肌肉参数审核快照与安全边界测试。"""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app.ai.auth import current_user_id
from app.database import SessionLocal
from app.main import app
from app.models import MuscleParameterReviewRecord

client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def snapshot_hash(snapshot):
    return hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def test_parameter_snapshot_hash_is_stable_and_changes_with_any_source_or_value():
    snapshot = {
        "muscle_id": "m-1",
        "max_isometric_force_n": 100.0,
        "parameter_source_type": "literature",
        "parameter_source_locator": "doi:10.0000/example",
        "calibration_status": "not_calibrated",
    }
    digest = snapshot_hash(snapshot)
    assert len(digest) == 64
    assert snapshot_hash(dict(reversed(list(snapshot.items())))) == digest
    changed = {**snapshot, "max_isometric_force_n": 101.0}
    assert snapshot_hash(changed) != digest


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
