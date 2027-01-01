import base64
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.ai.mhr_review_credentials import (
    MhrReviewCredentialError,
    MhrReviewCredentialKeyring,
    canonical_payload,
    verify_review_credential,
    _signature,
)


def keyring(key_id="k1", secret=b"credential-signing-key-32-bytes-minimum!!"):
    return MhrReviewCredentialKeyring.from_json(json.dumps({
        "active_key_id": key_id,
        "keys": [{"key_id": key_id, "secret_base64": base64.b64encode(secret).decode("ascii")}],
    }))


def signed_record(now=None, expires_delta=timedelta(days=1)):
    now = now or datetime(2027, 1, 1, tzinfo=timezone.utc)
    ring = keyring()
    payload = {
        "credential_version": 1,
        "credential_id": "cred-1",
        "review_id": "review-1",
        "entity_id": "life-1",
        "model_family": "mhr-global",
        "document_revision": 1,
        "mapping_document_sha256": "b" * 64,
        "decision": "approved",
        "key_id": "k1",
        "issued_at": now.isoformat().replace("+00:00", "Z"),
        "expires_at": (now + expires_delta).isoformat().replace("+00:00", "Z"),
        "asset_bindings": {
            kind: {"asset_id": kind + "-asset", "sha256": "a" * 64, "revision": 1}
            for kind in ("source_model", "reference_pose", "target_rig", "metadata")
        },
    }
    raw = canonical_payload(payload)
    record = SimpleNamespace(
        status="active", issued_at=now, expires_at=now + expires_delta,
        key_id="k1", payload_json=raw, signature=_signature(ring.keys["k1"], raw),
        credential_id="cred-1", review_id="review-1", entity_id="life-1",
    )
    return ring, record, payload


def test_keyring_rejects_short_secret_and_missing_active_key():
    with pytest.raises(MhrReviewCredentialError):
        MhrReviewCredentialKeyring.from_json(json.dumps({
            "active_key_id": "k1",
            "keys": [{"key_id": "k1", "secret_base64": base64.b64encode(b"short").decode()}],
        }))
    with pytest.raises(MhrReviewCredentialError):
        MhrReviewCredentialKeyring.from_json(json.dumps({
            "active_key_id": "missing",
            "keys": [{"key_id": "k1", "secret_base64": base64.b64encode(b"x" * 32).decode()}],
        }))


def test_verifier_accepts_valid_credential_and_rejects_tampered_payload():
    ring, record, _ = signed_record()
    assert verify_review_credential(record, ring)["review_id"] == "review-1"
    record.payload_json = record.payload_json.replace("life-1", "life-2")
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record, ring)


def test_verifier_rejects_expired_or_revoked_credential():
    ring, record, _ = signed_record()
    record.status = "revoked"
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record, ring)
    record.status = "active"
    now = datetime(2027, 1, 2, tzinfo=timezone.utc)
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record, ring, now=now)


def test_verifier_rejects_database_expiry_tampering():
    ring, record, _ = signed_record()
    record.expires_at += timedelta(days=1)
    with pytest.raises(MhrReviewCredentialError, match="expiry time"):
        verify_review_credential(record, ring)


def test_verifier_rejects_missing_asset_binding():
    ring, record, payload = signed_record()
    payload["asset_bindings"].pop("metadata")
    record.payload_json = canonical_payload(payload)
    record.signature = _signature(ring.keys["k1"], record.payload_json)
    with pytest.raises(MhrReviewCredentialError, match="all four"):
        verify_review_credential(record, ring)


def test_verifier_rejects_unknown_key():
    ring, record, _ = signed_record()
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record, keyring("other"))
