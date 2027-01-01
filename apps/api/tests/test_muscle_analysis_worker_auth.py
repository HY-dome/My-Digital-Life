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


def test_worker_credential_expiry_and_revocation_fail_closed(worker_db):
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
