import base64
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.muscle_analysis_worker_auth import (
    AnalysisWorkerAuthError,
    authenticate_analysis_worker_request,
    parse_analysis_worker_keyring,
    register_analysis_worker_credential,
    revoke_analysis_worker_credential,
    purge_expired_analysis_worker_nonces,
    sign_analysis_worker_request,
)
from app.database import Base
from app.models import MuscleAnalysisWorkerNonceRecord

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
SECRET = bytes(range(32))
BODY = b'{"artifact_role":"metrics_json","metrics":{"synthetic":true}}'
FIELDS = {
    "method": "POST",
    "canonical_path": "/api/v1/muscle-analysis-worker/runs/run-1/artifacts",
    "body_sha256": __import__("hashlib").sha256(BODY).hexdigest(),
    "timestamp": str(int(NOW.timestamp())),
    "nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
    "worker_id": "analysis-worker-a",
    "key_id": "key-v1",
}


@pytest.fixture
def worker_db():
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        yield db
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _setup(db):
    register_analysis_worker_credential(
        db, worker_id="analysis-worker-a", key_id="key-v1",
        secret=SECRET, actor_id="deployment-operator", now=NOW,
    )
    db.commit()
    return {("analysis-worker-a", "key-v1"): SECRET}


def _signed_fields(secret=SECRET, **overrides):
    fields = dict(FIELDS)
    fields.update(overrides)
    signature = sign_analysis_worker_request(secret, **fields)
    return fields, signature


def test_worker_request_authenticates_and_consumes_nonce_atomically(worker_db):
    keyring = _setup(worker_db)
    fields, signature = _signed_fields()
    credential = authenticate_analysis_worker_request(
        worker_db, keyring=keyring, worker_id=fields["worker_id"],
        key_id=fields["key_id"], method=fields["method"],
        canonical_path=fields["canonical_path"], body=BODY,
        timestamp=fields["timestamp"], nonce=fields["nonce"],
        signature=signature, now=NOW,
    )
    assert credential.worker_id == "analysis-worker-a"
    assert worker_db.query(MuscleAnalysisWorkerNonceRecord).count() == 1
    worker_db.commit()


def test_worker_request_replay_is_rejected(worker_db):
    keyring = _setup(worker_db)
    fields, signature = _signed_fields()
    args = dict(
        keyring=keyring, worker_id=fields["worker_id"], key_id=fields["key_id"],
        method=fields["method"], canonical_path=fields["canonical_path"],
        body=BODY, timestamp=fields["timestamp"], nonce=fields["nonce"],
        signature=signature, now=NOW,
    )
    authenticate_analysis_worker_request(worker_db, **args)
    worker_db.commit()
    with pytest.raises(AnalysisWorkerAuthError, match="拒绝重放"):
        authenticate_analysis_worker_request(worker_db, **args)
    worker_db.rollback()


def test_worker_request_signature_binds_body_method_path_and_identity(worker_db):
    keyring = _setup(worker_db)
    fields, signature = _signed_fields()
    with pytest.raises(AnalysisWorkerAuthError, match="签名不匹配"):
        authenticate_analysis_worker_request(
            worker_db, keyring=keyring, worker_id=fields["worker_id"],
            key_id=fields["key_id"], method="PUT",
            canonical_path=fields["canonical_path"], body=BODY,
            timestamp=fields["timestamp"], nonce=fields["nonce"],
            signature=signature, now=NOW,
        )


def test_worker_request_rejects_expired_timestamp_and_unregistered_worker(worker_db):
    keyring = _setup(worker_db)
    fields, signature = _signed_fields()
    with pytest.raises(AnalysisWorkerAuthError, match="时间戳超出"):
        authenticate_analysis_worker_request(
            worker_db, keyring=keyring, worker_id=fields["worker_id"],
            key_id=fields["key_id"], method=fields["method"],
            canonical_path=fields["canonical_path"], body=BODY,
            timestamp=fields["timestamp"], nonce=fields["nonce"],
            signature=signature, now=NOW + timedelta(minutes=2),
        )
    with pytest.raises(AnalysisWorkerAuthError, match="未配置"):
        authenticate_analysis_worker_request(
            worker_db, keyring={}, worker_id=fields["worker_id"],
            key_id=fields["key_id"], method=fields["method"],
            canonical_path=fields["canonical_path"], body=BODY,
            timestamp=fields["timestamp"], nonce=fields["nonce"],
            signature=signature, now=NOW,
        )


def test_worker_keyring_rejects_short_duplicate_and_unknown_entries():
    valid = {"worker_id":"analysis-worker-a","key_id":"key-v1","secret_base64":base64.b64encode(SECRET).decode()}
    parsed = parse_analysis_worker_keyring(json.dumps([valid]))
    assert parsed[("analysis-worker-a", "key-v1")] == SECRET
    with pytest.raises(AnalysisWorkerAuthError):
        parse_analysis_worker_keyring(json.dumps([valid, valid]))
    short = dict(valid, secret_base64=base64.b64encode(b"short").decode())
    with pytest.raises(AnalysisWorkerAuthError):
        parse_analysis_worker_keyring(json.dumps([short]))
    unknown = dict(valid, unexpected=True)
    with pytest.raises(AnalysisWorkerAuthError):
        parse_analysis_worker_keyring(json.dumps([unknown]))


def test_worker_credential_stores_only_fingerprint_and_rejects_unsupported_scope(worker_db):
    record = register_analysis_worker_credential(
        worker_db, worker_id="analysis-worker-a", key_id="key-v1",
        secret=SECRET, actor_id="deployment-operator", now=NOW,
    )
    assert record.secret_fingerprint != base64.b64encode(SECRET).decode()
    assert not hasattr(record, "secret")
    assert not hasattr(record, "secret_base64")
    with pytest.raises(AnalysisWorkerAuthError, match="不受支持"):
        register_analysis_worker_credential(
            worker_db, worker_id="worker-b", key_id="key-v1",
            secret=SECRET, actor_id="deployment-operator",
            scopes=["analysis_run:admin"], now=NOW,
        )


def test_worker_nonce_rolls_back_with_callers_transaction(worker_db):
    keyring = _setup(worker_db)
    fields, signature = _signed_fields(nonce="QUJDREVGR0hJSktMTU5PUFFSU1RVVldY")
    authenticate_analysis_worker_request(
        worker_db, keyring=keyring, worker_id=fields["worker_id"],
        key_id=fields["key_id"], method=fields["method"],
        canonical_path=fields["canonical_path"], body=BODY,
        timestamp=fields["timestamp"], nonce=fields["nonce"],
        signature=signature, now=NOW,
    )
    worker_db.rollback()
    assert worker_db.query(MuscleAnalysisWorkerNonceRecord).count() == 0


def test_worker_credential_expiry_fails_closed(worker_db):
    keyring = _setup(worker_db)
    record = worker_db.query(__import__("app.models", fromlist=["MuscleAnalysisWorkerCredentialRecord"]).MuscleAnalysisWorkerCredentialRecord).one()
    record.expires_at = NOW - timedelta(seconds=1)
    worker_db.commit()
    fields, signature = _signed_fields(nonce="YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4")
    with pytest.raises(AnalysisWorkerAuthError, match="已过期"):
        authenticate_analysis_worker_request(
            worker_db, keyring=keyring, worker_id=fields["worker_id"],
            key_id=fields["key_id"], method=fields["method"],
            canonical_path=fields["canonical_path"], body=BODY,
            timestamp=fields["timestamp"], nonce=fields["nonce"],
            signature=signature, now=NOW,
        )



def test_worker_credential_revocation_is_auditable_and_fails_closed(worker_db):
    from app.models import MuscleAnalysisWorkerCredentialRecord

    keyring = _setup(worker_db)
    record = worker_db.query(MuscleAnalysisWorkerCredentialRecord).one()
    revoked = revoke_analysis_worker_credential(
        worker_db, worker_id="analysis-worker-a", key_id="key-v1",
        actor_id="security-operator", now=NOW,
    )
    assert revoked.credential_id == record.credential_id
    assert revoked.status == "revoked"
    assert revoked.revoked_at == NOW
    assert revoked.revoked_by_actor_id == "security-operator"
    worker_db.commit()

    fields, signature = _signed_fields(nonce="YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4")
    with pytest.raises(AnalysisWorkerAuthError, match="已撤销"):
        authenticate_analysis_worker_request(
            worker_db, keyring=keyring, worker_id=fields["worker_id"],
            key_id=fields["key_id"], method=fields["method"],
            canonical_path=fields["canonical_path"], body=BODY,
            timestamp=fields["timestamp"], nonce=fields["nonce"],
            signature=signature, now=NOW,
        )


def test_worker_credential_revocation_is_idempotent_and_unknown_key_fails(worker_db):
    keyring = _setup(worker_db)
    first = revoke_analysis_worker_credential(
        worker_db, worker_id="analysis-worker-a", key_id="key-v1",
        actor_id="security-operator", now=NOW,
    )
    second = revoke_analysis_worker_credential(
        worker_db, worker_id="analysis-worker-a", key_id="key-v1",
        actor_id="security-operator", now=NOW + timedelta(seconds=1),
    )
    assert second.revoked_at == first.revoked_at
    with pytest.raises(AnalysisWorkerAuthError, match="凭证不存在"):
        revoke_analysis_worker_credential(
            worker_db, worker_id="missing-worker", key_id="key-v1",
            actor_id="security-operator", now=NOW,
        )


def test_worker_nonce_cleanup_deletes_only_expired_rows_in_bounded_batches(worker_db):
    from app.models import MuscleAnalysisWorkerCredentialRecord

    _setup(worker_db)
    credential = worker_db.query(MuscleAnalysisWorkerCredentialRecord).one()
    expired = MuscleAnalysisWorkerNonceRecord(
        nonce_record_id="expired-nonce-001", credential_id=credential.credential_id,
        worker_id="analysis-worker-a", key_id="key-v1",
        nonce="MDEyMzQ1Njc4OWFiY2RlZg", request_sha256="a" * 64,
        created_at=NOW - timedelta(minutes=20), expires_at=NOW - timedelta(minutes=10),
    )
    current = MuscleAnalysisWorkerNonceRecord(
        nonce_record_id="active-nonce-001", credential_id=credential.credential_id,
        worker_id="analysis-worker-a", key_id="key-v1",
        nonce="QUJDREVGR0hJSktMTU5PUFFSU1RVVldY", request_sha256="b" * 64,
        created_at=NOW - timedelta(minutes=1), expires_at=NOW + timedelta(minutes=9),
    )
    worker_db.add_all([expired, current])
    worker_db.commit()

    assert purge_expired_analysis_worker_nonces(worker_db, now=NOW, batch_size=1) == 1
    worker_db.commit()
    remaining = worker_db.query(MuscleAnalysisWorkerNonceRecord).all()
    assert [row.nonce_record_id for row in remaining] == ["active-nonce-001"]
    assert purge_expired_analysis_worker_nonces(worker_db, now=NOW, batch_size=1) == 0
    with pytest.raises(AnalysisWorkerAuthError, match="批次大小"):
        purge_expired_analysis_worker_nonces(worker_db, now=NOW, batch_size=0)



def test_analysis_worker_admin_provisions_only_deployment_keyring_secret(monkeypatch):
    import base64
    import json
    import hashlib
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self):
            self.committed = False
            self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True

    fake_db = FakeSession()
    observed = {}
    secret = b"x" * 32
    record = SimpleNamespace(
        credential_id="worker-credential-001", worker_id="worker-admin-test",
        key_id="key-v1", secret_fingerprint=hashlib.sha256(secret).hexdigest(),
        scopes_json=["analysis_task:claim", "analysis_artifact:write"],
        status="active", created_by_actor_id="security-operator", expires_at=None,
    )
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    monkeypatch.setattr(main_module, "register_analysis_worker_credential",
        lambda db, **kwargs: (observed.update(kwargs), record)[1])
    monkeypatch.setenv("ANALYSIS_WORKER_HMAC_KEYRING_JSON", json.dumps([{
        "worker_id": "worker-admin-test", "key_id": "key-v1",
        "secret_base64": base64.b64encode(secret).decode(),
    }]))
    token = "worker-admin-token-with-at-least-32-characters"
    monkeypatch.setenv("ANALYSIS_WORKER_ADMIN_KEYRING_JSON", json.dumps([{
        "operator_id": "security-operator",
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
    }]))
    client = TestClient(main_module.app, headers={
        "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
        "X-Analysis-Worker-Admin-Authorization": f"Bearer {token}",
    })
    response = client.post(
        "/api/v1/muscle-analysis-worker-admin/credentials",
        json={
            "worker_id": "worker-admin-test", "key_id": "key-v1",
            "scopes": ["analysis_task:claim", "analysis_artifact:write"],
        },
    )
    assert response.status_code == 201, response.text
    assert fake_db.committed is True
    assert observed["actor_id"] == "security-operator"
    assert observed["secret"] == secret
    assert "secret" not in response.json()


def test_analysis_worker_admin_rejects_missing_independent_admin_token(monkeypatch):
    import hashlib
    import json
    import app.main as main_module
    from fastapi.testclient import TestClient

    valid_admin_token = "worker-admin-token-with-at-least-32-characters"
    monkeypatch.setenv("ANALYSIS_WORKER_ADMIN_KEYRING_JSON", json.dumps([{
        "operator_id": "security-operator",
        "token_sha256": hashlib.sha256(valid_admin_token.encode()).hexdigest(),
    }]))
    client = TestClient(main_module.app, headers={
        "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
    })
    response = client.post(
        "/api/v1/muscle-analysis-worker-admin/credentials",
        json={
            "worker_id": "worker-admin-test", "key_id": "key-v1",
            "scopes": ["analysis_artifact:write"],
        },
    )
    assert response.status_code == 401



def test_analysis_worker_admin_revokes_credential_with_authenticated_operator(monkeypatch):
    import hashlib
    import json
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self): self.committed = False; self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True

    fake_db = FakeSession()
    observed = {}
    token = "worker-admin-token-with-at-least-32-characters"
    record = SimpleNamespace(
        credential_id="worker-credential-001", worker_id="worker-admin-test",
        key_id="key-v1", status="revoked",
        revoked_at=datetime(2027, 1, 2, tzinfo=timezone.utc),
        revoked_by_actor_id="security-operator",
    )
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    def fake_revoke(db, **kwargs):
        observed.update(kwargs)
        return record
    monkeypatch.setattr(main_module, "revoke_analysis_worker_credential", fake_revoke)
    monkeypatch.setenv("ANALYSIS_WORKER_ADMIN_KEYRING_JSON", json.dumps([{
        "operator_id": "security-operator",
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
    }]))
    client = TestClient(main_module.app, headers={
        "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
        "X-Analysis-Worker-Admin-Authorization": f"Bearer {token}",
    })
    response = client.post(
        "/api/v1/muscle-analysis-worker-admin/credentials/worker-admin-test/key-v1/revoke",
    )
    assert response.status_code == 200, response.text
    assert fake_db.committed is True
    assert observed == {
        "worker_id": "worker-admin-test", "key_id": "key-v1",
        "actor_id": "security-operator",
    }
    assert response.json()["revoked_by_actor_id"] == "security-operator"



def test_analysis_worker_admin_expires_stale_leases_without_retry(monkeypatch):
    import hashlib
    import json
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self): self.committed = False; self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True

    fake_db = FakeSession()
    token = "worker-admin-token-with-at-least-32-characters"
    observed = {}
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    def fake_expire(db, **kwargs):
        observed.update(kwargs)
        return 3
    monkeypatch.setattr(main_module, "fail_expired_analysis_worker_leases", fake_expire)
    monkeypatch.setenv("ANALYSIS_WORKER_ADMIN_KEYRING_JSON", json.dumps([{
        "operator_id": "security-operator",
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
    }]))
    client = TestClient(main_module.app, headers={
        "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
        "X-Analysis-Worker-Admin-Authorization": f"Bearer {token}",
    })
    response = client.post(
        "/api/v1/muscle-analysis-worker-admin/leases/expire",
        json={"batch_size": 25},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "failed_runs": 3, "batch_size": 25, "automatic_retry": False,
    }
    assert observed == {"batch_size": 25}
    assert fake_db.committed is True


def test_worker_manifest_integrity_rejects_tampering_and_duplicate_files():
    import hashlib
    from app.ai.muscle_analysis_worker_inputs import (
        AnalysisWorkerInputError, verify_worker_manifest_integrity,
    )
    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "files": [{
            "file_id": "file-1",
            "byte_length": 12,
            "sha256": hashlib.sha256(b"input-bytes").hexdigest(),
        }],
    }
    canonical = json.dumps(
        manifest, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    verify_worker_manifest_integrity(manifest, digest)
    tampered = {**manifest, "files": [{**manifest["files"][0], "byte_length": 13}]}
    with pytest.raises(AnalysisWorkerInputError, match="SHA-256"):
        verify_worker_manifest_integrity(tampered, digest)
    duplicate = {**manifest, "files": manifest["files"] * 2}
    duplicate_digest = hashlib.sha256(json.dumps(
        duplicate, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()
    with pytest.raises(AnalysisWorkerInputError, match="重复"):
        verify_worker_manifest_integrity(duplicate, duplicate_digest)
    with pytest.raises(AnalysisWorkerInputError, match="重复或无效"):
        unsafe = {**manifest, "files": [{**manifest["files"][0], "file_id": "../outside"}]}
        unsafe_digest = hashlib.sha256(json.dumps(
            unsafe, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")).hexdigest()
        verify_worker_manifest_integrity(unsafe, unsafe_digest)


def test_worker_routes_require_api_bearer_in_addition_to_hmac_headers(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main as main_module

    monkeypatch.setenv("API_AUTH_TOKEN", "worker-api-token-" + "x" * 40)
    client = TestClient(main_module.app)
    response = client.post(
        "/api/v1/muscle-analysis-worker/tasks/claim",
        headers={
            "Content-Type": "application/json",
            "X-Analysis-Worker-ID": "analysis-worker-a",
            "X-Analysis-Worker-Key-ID": "key-v1",
            "X-Analysis-Worker-Timestamp": "1798891200",
            "X-Analysis-Worker-Nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
            "X-Analysis-Worker-Signature": "A" * 43,
        },
        json={"lease_duration_seconds": 180},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "A valid bearer token is required"
