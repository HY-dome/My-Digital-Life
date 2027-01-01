import base64, json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from app.ai.mhr_review_credentials import MhrReviewCredentialError, MhrReviewCredentialKeyring, canonical_payload, verify_review_credential, _signature

def keyring(key_id="k1", secret=b"credential-signing-key-32-bytes-minimum!!"):
    return MhrReviewCredentialKeyring.from_json(json.dumps({
        "active_key_id": key_id,
        "keys": [{"key_id": key_id, "secret_base64": base64.b64encode(secret).decode("ascii")}],
    }))

def test_keyring_rejects_short_secret_and_missing_active_key():
    with pytest.raises(MhrReviewCredentialError):
        MhrReviewCredentialKeyring.from_json(json.dumps({"active_key_id":"k1","keys":[{"key_id":"k1","secret_base64":base64.b64encode(b"short").decode()}]}))
    with pytest.raises(MhrReviewCredentialError):
        MhrReviewCredentialKeyring.from_json(json.dumps({"active_key_id":"missing","keys":[{"key_id":"k1","secret_base64":base64.b64encode(b"x"*32).decode()}]}))

def test_verifier_rejects_tampered_payload_and_signature():
    ring = keyring()
    now = datetime(2027,1,1,tzinfo=timezone.utc)
    payload = {"credential_version":1,"credential_id":"cred-1","review_id":"review-1","entity_id":"life-1","decision":"approved","key_id":"k1"}
    raw = canonical_payload(payload)
    record = SimpleNamespace(status="active",expires_at=now+timedelta(days=1),key_id="k1",payload_json=raw,
        signature=_signature(ring.keys["k1"],raw),credential_id="cred-1",review_id="review-1",entity_id="life-1")
    assert verify_review_credential(record,ring,now=now)["review_id"] == "review-1"
    record.payload_json = raw.replace("life-1","life-2")
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record,ring,now=now)

def test_verifier_rejects_expired_or_revoked_credential():
    ring=keyring()
    now=datetime(2027,1,1,tzinfo=timezone.utc)
    record=SimpleNamespace(status="revoked",expires_at=now+timedelta(days=1),key_id="k1",payload_json="{}",signature="",credential_id="c",review_id="r",entity_id="e")
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record,ring,now=now)


def test_verifier_rejects_expired_credential_and_unknown_key():
    ring = keyring()
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    payload = {"credential_version": 1, "credential_id": "c", "review_id": "r",
               "entity_id": "e", "decision": "approved", "key_id": "k1"}
    raw = canonical_payload(payload)
    record = SimpleNamespace(status="active", expires_at=now, key_id="k1",
        payload_json=raw, signature=_signature(ring.keys["k1"], raw),
        credential_id="c", review_id="r", entity_id="e")
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record, ring, now=now)
    record.expires_at = now + timedelta(days=1)
    with pytest.raises(MhrReviewCredentialError):
        verify_review_credential(record, keyring("other"), now=now)
