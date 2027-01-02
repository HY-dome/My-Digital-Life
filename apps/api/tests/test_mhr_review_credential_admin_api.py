import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import (
    LifeRecord, MhrMappingReviewEventRecord, MhrMappingReviewRecord,
    MhrReviewCredentialRecord,
)

client = TestClient(app)
BOOTSTRAP = "credential-admin-api-bootstrap-secret-32-bytes"
OWNER_PASSWORD = "credential-admin-owner-password-long-enough"
OPERATOR_TOKEN = "credential-admin-api-operator-token-" + "q" * 40


def _owner(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "credential-owner-" + uuid4().hex[:12]
    registered = client.post("/api/v1/auth/register", json={
        "bootstrap_token": BOOTSTRAP, "username": username, "password": OWNER_PASSWORD,
    })
    assert registered.status_code == 200, registered.text
    logged_in = client.post("/api/v1/auth/login", json={
        "username": username, "password": OWNER_PASSWORD,
    })
    assert logged_in.status_code == 200, logged_in.text
    return logged_in.json()["user"]["user_id"], {
        "Authorization": f"Bearer {logged_in.json()['access_token']}",
    }


def _credential(owner_id, entity_id):
    review_id, credential_id = str(uuid4()), str(uuid4())
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(LifeRecord(entity_id=entity_id, owner_user_id=owner_id))
        db.flush()
        db.add(MhrMappingReviewRecord(
            review_id=review_id, entity_id=entity_id, model_family="MHR v1",
            document_revision=1, decision="approved", mapping_document_json="{}",
            mapping_document_sha256="a" * 64, source_model_sha256="b" * 64,
            source_reference_pose_sha256="c" * 64, target_rig_sha256="d" * 64,
            metadata_revision="test", submitted_by=owner_id,
        ))
        db.flush()
        db.add(MhrMappingReviewEventRecord(
            event_id=str(uuid4()), review_id=review_id, event_sequence=1,
            event_type="approved", actor_user_id=owner_id, note="fixture",
        ))
        db.add(MhrReviewCredentialRecord(
            credential_id=credential_id, review_id=review_id, entity_id=entity_id,
            key_id="test-key", payload_json="{}", signature="s" * 43,
            status="active", issued_at=now, expires_at=now + timedelta(days=1),
        ))
        db.commit()
    return credential_id, review_id


def _admin_headers(owner_headers, monkeypatch, token=OPERATOR_TOKEN):
    monkeypatch.setenv("MHR_REVIEW_CREDENTIAL_ADMIN_KEYRING_JSON", json.dumps([{
        "operator_id": "credential-operator-test",
        "token_sha256": hashlib.sha256(OPERATOR_TOKEN.encode()).hexdigest(),
    }]))
    return {
        **owner_headers,
        "X-MHR-Review-Credential-Admin-Authorization": f"Bearer {token}",
    }


def test_credential_revocation_requires_owner_and_dedicated_operator(monkeypatch):
    owner_id, owner_headers = _owner(monkeypatch)
    entity_id = str(uuid4())
    credential_id, review_id = _credential(owner_id, entity_id)
    url = f"/api/v1/life/{entity_id}/mhr/mapping-review-credentials/{credential_id}/revoke"
    payload = {"reason": "撤销测试凭证"}

    missing_operator = client.post(url, headers=owner_headers, json=payload)
    assert missing_operator.status_code == 401

    headers = _admin_headers(owner_headers, monkeypatch)
    revoked = client.post(url, headers=headers, json=payload)
    assert revoked.status_code == 200, revoked.text
    body = revoked.json()
    assert body["status"] == "revoked"
    assert body["revocation_reason"] == payload["reason"]
    assert "signature" not in body and "payload_json" not in body

    with SessionLocal() as db:
        credential = db.get(MhrReviewCredentialRecord, credential_id)
        events = db.query(MhrMappingReviewEventRecord).filter_by(review_id=review_id).order_by(
            MhrMappingReviewEventRecord.event_sequence
        ).all()
        assert credential.status == "revoked"
        assert len(events) == 2
        assert events[-1].event_type == "revoked"
        assert events[-1].actor_user_id == owner_id
        assert "credential-operator-test" in events[-1].note


def test_credential_revocation_rejects_invalid_operator_and_repeated_revoke(monkeypatch):
    owner_id, owner_headers = _owner(monkeypatch)
    entity_id = str(uuid4())
    credential_id, _ = _credential(owner_id, entity_id)
    url = f"/api/v1/life/{entity_id}/mhr/mapping-review-credentials/{credential_id}/revoke"
    bad = _admin_headers(owner_headers, monkeypatch, token="wrong-token-" + "x" * 40)
    assert client.post(url, headers=bad, json={"reason": "test"}).status_code == 401
    good = _admin_headers(owner_headers, monkeypatch)
    assert client.post(url, headers=good, json={"reason": "test"}).status_code == 200
    assert client.post(url, headers=good, json={"reason": "again"}).status_code == 409
