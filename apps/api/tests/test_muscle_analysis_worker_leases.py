from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.ai.muscle_analysis_worker_auth import (
    WORKER_SCOPE_TASK_CLAIM,
    register_analysis_worker_credential,
    revoke_analysis_worker_credential,
)
from app.ai.muscle_analysis_worker_leases import (
    AnalysisWorkerLeaseError,
    claim_analysis_worker_task,
    heartbeat_analysis_worker_lease,
    validate_analysis_worker_lease,
    fail_expired_analysis_worker_leases,
)
from app.ai.muscle_parameter_analysis_run_lifecycle import append_analysis_run_event, read_analysis_run_event_chain
from app.database import Base
from app.models import LifeRecord, MuscleAnalysisWorkerCredentialRecord, MuscleAnalysisWorkerTaskLeaseRecord, MuscleParameterAnalysisRunArtifactRecord, MuscleParameterAnalysisRunRecord, UserRecord

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
SECRET = bytes(range(32))


@pytest.fixture
def lease_db():
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE muscle_parameter_analysis_run_events (
                event_id VARCHAR(36) PRIMARY KEY,
                run_id VARCHAR(36) NOT NULL,
                sequence INTEGER NOT NULL,
                from_status VARCHAR(16) NOT NULL,
                to_status VARCHAR(16) NOT NULL,
                actor_id VARCHAR(128) NOT NULL,
                reason VARCHAR(512) NOT NULL,
                previous_event_sha256 VARCHAR(64) NOT NULL,
                event_sha256 VARCHAR(64) NOT NULL,
                created_at DATETIME NOT NULL,
                CONSTRAINT uq_muscle_analysis_run_event_sequence UNIQUE (run_id, sequence)
            )
        """))
    with factory() as db:
        db.add(UserRecord(user_id="user-1", username="lease-test", password_hash="not-a-real-password"))
        db.add(LifeRecord(entity_id="life-1", owner_user_id="user-1"))
        db.flush()
        db.add(MuscleParameterAnalysisRunRecord(
            run_id="run-1", entity_id="life-1", validation_id="validation-1",
            owner_user_id="user-1", status="prepared",
            manifest_schema_version="test-v1", input_manifest_json={},
            input_manifest_sha256="a" * 64, analysis_code_commit="b" * 40,
            dependency_lock_sha256="c" * 64, created_at=NOW,
        ))
        register_analysis_worker_credential(
            db, worker_id="worker-1", key_id="key-1", secret=SECRET,
            actor_id="deployment-admin",
            scopes=[WORKER_SCOPE_TASK_CLAIM, "analysis_artifact:write"], now=NOW,
        )
        db.flush()
        append_analysis_run_event(
            db, run_id="run-1", actor_id="owner-1",
            to_status="queued", reason="test queue", now=NOW,
        )
        db.commit()
        yield db
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_claim_creates_one_lease_and_transitions_event_ledger(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1",
        lease_duration_seconds=90, now=NOW,
    )
    lease_db.commit()
    assert result["run_id"] == "run-1"
    assert len(result["lease_token"]) >= 40
    lease = lease_db.execute(text("""
        SELECT lease_token_sha256, expires_at, attempt_count
        FROM muscle_analysis_worker_task_leases WHERE run_id='run-1'
    """)).one()
    assert lease.lease_token_sha256 != result["lease_token"]
    assert lease.attempt_count == 1
    assert lease_db.execute(text("""
        SELECT to_status FROM muscle_parameter_analysis_run_events
        WHERE run_id='run-1' ORDER BY sequence DESC LIMIT 1
    """)).scalar_one() == "running"


def test_claim_transaction_rollback_is_atomic_and_second_claim_is_rejected(lease_db):
    claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1", now=NOW,
    )
    lease_db.rollback()
    assert lease_db.execute(text(
        "SELECT COUNT(*) FROM muscle_analysis_worker_task_leases WHERE run_id='run-1'"
    )).scalar_one() == 0
    assert read_analysis_run_event_chain(lease_db, run_id="run-1")[-1]["to_status"] == "queued"

    claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1", now=NOW,
    )
    lease_db.commit()
    with pytest.raises(AnalysisWorkerLeaseError, match="没有可领取"):
        claim_analysis_worker_task(
            lease_db, worker_id="worker-1", key_id="key-1",
            now=NOW + timedelta(seconds=1),
        )


def test_heartbeat_requires_owner_token_and_unexpired_lease(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1", now=NOW,
    )
    lease_db.commit()
    with pytest.raises(AnalysisWorkerLeaseError, match="不匹配"):
        heartbeat_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            lease_token="x" * 48, now=NOW + timedelta(seconds=10),
        )
    with pytest.raises(AnalysisWorkerLeaseError, match="不属于"):
        heartbeat_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-2",
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=10),
        )
    renewed = heartbeat_analysis_worker_lease(
        lease_db, run_id="run-1", worker_id="worker-1",
        lease_token=result["lease_token"], lease_duration_seconds=120,
        now=NOW + timedelta(seconds=10),
    )
    assert renewed.expires_at == NOW + timedelta(seconds=130)
    lease_db.commit()


def test_revoked_credential_cannot_renew_existing_lease(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1", now=NOW,
    )
    lease_db.commit()
    revoke_analysis_worker_credential(
        lease_db, worker_id="worker-1", key_id="key-1",
        actor_id="security-operator", now=NOW + timedelta(seconds=5),
    )
    lease_db.commit()
    with pytest.raises(AnalysisWorkerLeaseError, match="已撤销"):
        heartbeat_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=10),
        )


def test_expired_lease_cannot_be_revived(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1",
        lease_duration_seconds=30, now=NOW,
    )
    lease_db.commit()
    with pytest.raises(AnalysisWorkerLeaseError, match="已过期"):
        heartbeat_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=30),
        )


def test_claim_rejects_credential_without_claim_scope(lease_db):
    register_analysis_worker_credential(
        lease_db, worker_id="worker-1", key_id="artifact-only",
        secret=bytes(reversed(range(32))), actor_id="deployment-admin",
        scopes=["analysis_artifact:write"], now=NOW,
    )
    lease_db.commit()
    with pytest.raises(AnalysisWorkerLeaseError, match="缺少任务领取权限"):
        claim_analysis_worker_task(
            lease_db, worker_id="worker-1", key_id="artifact-only", now=NOW,
        )


def test_claim_rejects_invalid_lease_duration(lease_db):
    with pytest.raises(AnalysisWorkerLeaseError, match="租约时长"):
        claim_analysis_worker_task(
            lease_db, worker_id="worker-1", key_id="key-1",
            lease_duration_seconds=1, now=NOW,
        )



def test_validate_lease_accepts_only_matching_worker_credential_and_token(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1", now=NOW,
    )
    lease_db.commit()

    lease = validate_analysis_worker_lease(
        lease_db, run_id="run-1", worker_id="worker-1",
        credential_id=lease_db.query(MuscleAnalysisWorkerCredentialRecord).one().credential_id,
        lease_token=result["lease_token"], now=NOW + timedelta(seconds=1),
    )
    assert lease.run_id == "run-1"

    with pytest.raises(AnalysisWorkerLeaseError, match="不属于"):
        validate_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            credential_id="different-credential",
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=1),
        )

    with pytest.raises(AnalysisWorkerLeaseError, match="不匹配"):
        validate_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            credential_id=lease.credential_id,
            lease_token="Z" * 48, now=NOW + timedelta(seconds=1),
        )


def test_validate_lease_rejects_revoked_credential(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1", now=NOW,
    )
    lease_db.commit()
    credential = revoke_analysis_worker_credential(
        lease_db, worker_id="worker-1", key_id="key-1",
        actor_id="security-operator", now=NOW + timedelta(seconds=5),
    )
    lease_db.commit()

    with pytest.raises(AnalysisWorkerLeaseError, match="已撤销"):
        validate_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            credential_id=credential.credential_id,
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=10),
        )


def test_validate_lease_rejects_expired_lease(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1",
        lease_duration_seconds=30, now=NOW,
    )
    lease_db.commit()

    with pytest.raises(AnalysisWorkerLeaseError, match="已过期"):
        validate_analysis_worker_lease(
            lease_db, run_id="run-1", worker_id="worker-1",
            credential_id=lease_db.query(MuscleAnalysisWorkerCredentialRecord).one().credential_id,
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=30),
        )



def test_expired_worker_lease_is_failed_without_automatic_requeue(lease_db):
    result = claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1",
        lease_duration_seconds=30, now=NOW,
    )
    lease_db.commit()

    assert fail_expired_analysis_worker_leases(
        lease_db, now=NOW + timedelta(seconds=30), batch_size=10,
    ) == 1
    lease_db.commit()
    chain = read_analysis_run_event_chain(lease_db, run_id=result["run_id"])
    assert chain[-1]["to_status"] == "failed"
    assert chain[-1]["actor_id"] == "analysis-worker-lease-sweeper"
    assert lease_db.execute(text(
        "SELECT resolved_at FROM muscle_analysis_worker_task_leases WHERE run_id='run-1'"
    )).scalar_one() is not None
    assert fail_expired_analysis_worker_leases(
        lease_db, now=NOW + timedelta(seconds=60), batch_size=10,
    ) == 0


def test_expired_worker_lease_sweep_rejects_invalid_batch_size(lease_db):
    with pytest.raises(AnalysisWorkerLeaseError, match="批次大小"):
        fail_expired_analysis_worker_leases(lease_db, now=NOW, batch_size=0)
    with pytest.raises(AnalysisWorkerLeaseError, match="批次大小"):
        fail_expired_analysis_worker_leases(lease_db, now=NOW, batch_size=501)



def test_expired_lease_sweep_fails_closed_on_corrupt_event_chain(lease_db):
    claim_analysis_worker_task(
        lease_db, worker_id="worker-1", key_id="key-1",
        lease_duration_seconds=30, now=NOW,
    )
    lease_db.commit()
    lease_db.execute(text(
        "UPDATE muscle_parameter_analysis_run_events SET reason='tampered' WHERE run_id='run-1' AND sequence=1"
    ))
    lease_db.commit()

    with pytest.raises(AnalysisWorkerLeaseError, match="事件链校验失败"):
        fail_expired_analysis_worker_leases(
            lease_db, now=NOW + timedelta(seconds=30), batch_size=10,
        )
    assert lease_db.execute(text(
        "SELECT resolved_at FROM muscle_analysis_worker_task_leases WHERE run_id='run-1'"
    )).scalar_one() is None

def test_complete_worker_task_requires_required_artifacts_and_closes_lease(lease_db):
    from app.ai.muscle_analysis_worker_leases import complete_analysis_worker_task
    result = claim_analysis_worker_task(lease_db, worker_id="worker-1", key_id="key-1", now=NOW)
    lease_db.commit()
    with pytest.raises(AnalysisWorkerLeaseError, match="必需产物"):
        complete_analysis_worker_task(lease_db, run_id="run-1", worker_id="worker-1",
            credential_id=lease_db.query(MuscleAnalysisWorkerCredentialRecord).one().credential_id,
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=1))
    lease_db.rollback()
    credential_id = lease_db.query(MuscleAnalysisWorkerCredentialRecord).one().credential_id
    for role, artifact_id, digest in (
        ("metrics_json", "metrics-artifact", "a" * 64),
        ("validation_report_json", "report-artifact", "b" * 64),
    ):
        lease_db.add(MuscleParameterAnalysisRunArtifactRecord(
            artifact_id=artifact_id, run_id="run-1", artifact_role=role,
            schema_version="test-v1", storage_key="aa/" + digest,
            sha256=digest, byte_length=1, media_type="application/json",
            metadata_json={}, created_by_actor_id="worker-1", created_at=NOW))
    lease_db.commit()
    event = complete_analysis_worker_task(lease_db, run_id="run-1", worker_id="worker-1",
        credential_id=credential_id, lease_token=result["lease_token"], now=NOW + timedelta(seconds=2))
    lease_db.commit()
    assert event["to_status"] == "completed"
    lease = lease_db.query(MuscleAnalysisWorkerTaskLeaseRecord).one()
    assert lease.resolved_at == NOW + timedelta(seconds=2)
    with pytest.raises(AnalysisWorkerLeaseError, match="已解决"):
        heartbeat_analysis_worker_lease(lease_db, run_id="run-1", worker_id="worker-1",
            lease_token=result["lease_token"], now=NOW + timedelta(seconds=3))


def test_worker_failure_is_terminal_and_does_not_retry(lease_db):
    from app.ai.muscle_analysis_worker_leases import fail_analysis_worker_task
    result = claim_analysis_worker_task(lease_db, worker_id="worker-1", key_id="key-1", now=NOW)
    lease_db.commit()
    credential_id = lease_db.query(MuscleAnalysisWorkerCredentialRecord).one().credential_id
    event = fail_analysis_worker_task(lease_db, run_id="run-1", worker_id="worker-1",
        credential_id=credential_id, lease_token=result["lease_token"],
        reason="worker_execution_error", now=NOW + timedelta(seconds=1))
    lease_db.commit()
    assert event["to_status"] == "failed"
    assert read_analysis_run_event_chain(lease_db, run_id="run-1")[-1]["to_status"] == "failed"
