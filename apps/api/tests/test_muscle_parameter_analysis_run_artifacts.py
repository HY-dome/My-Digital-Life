"""分析运行结果产物内容寻址、所有者访问与完成门槛测试。"""
import hashlib
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.muscle_experimental_data_files import MuscleExperimentalDataFileStore
from app.ai.muscle_parameter_analysis_run_artifacts import (
    AnalysisRunArtifactError,
    list_owned_analysis_run_artifacts,
    read_owned_analysis_run_artifact,
    register_analysis_run_artifact,
)
from app.ai.muscle_parameter_analysis_run_lifecycle import (
    AnalysisRunLifecycleError,
    append_analysis_run_event,
)
from app.models import MuscleParameterAnalysisRunRecord

MIGRATIONS = Path(__file__).parents[1] / "migrations" / "versions"


def _load_migration(filename, name, connection):
    path = MIGRATIONS / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.op = Operations(MigrationContext.configure(connection))
    module.upgrade()


@pytest.fixture
def artifact_context(tmp_path):
    engine = create_engine("sqlite://")
    connection = engine.connect()
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("""
        CREATE TABLE muscle_parameter_analysis_runs (
            run_id VARCHAR(36) PRIMARY KEY,
            entity_id VARCHAR(36) NOT NULL,
            validation_id VARCHAR(36) NOT NULL,
            owner_user_id VARCHAR(36) NOT NULL,
            status VARCHAR(16) NOT NULL,
            manifest_schema_version VARCHAR(64) NOT NULL,
            input_manifest_json JSON NOT NULL,
            input_manifest_sha256 VARCHAR(64) NOT NULL,
            analysis_code_commit VARCHAR(64) NOT NULL,
            dependency_lock_sha256 VARCHAR(64) NOT NULL,
            created_at DATETIME NOT NULL
        )
    """))
    connection.execute(text("""
        INSERT INTO muscle_parameter_analysis_runs
        VALUES ('run-1', 'life-1', 'validation-1', 'owner-1', 'prepared',
                'manifest-v1', '{}', :digest, :commit, :digest, CURRENT_TIMESTAMP)
    """), {"digest": "a" * 64, "commit": "b" * 40})
    connection.commit()
    _load_migration(
        "0065_muscle_analysis_run_events.py", "artifact_test_events_migration", connection,
    )
    _load_migration(
        "0066_muscle_analysis_run_artifacts.py", "artifact_test_artifacts_migration", connection,
    )
    db = Session(bind=connection, expire_on_commit=False)
    store = MuscleExperimentalDataFileStore(tmp_path / "objects")
    yield db, connection, engine, store
    db.close()
    connection.close()
    engine.dispose()


def _start_run(db):
    append_analysis_run_event(
        db, run_id="run-1", actor_id="owner-1", to_status="queued",
        reason="test queue",
    )
    db.commit()
    append_analysis_run_event(
        db, run_id="run-1", actor_id="worker-1", to_status="running",
        reason="worker started",
    )
    db.commit()


def test_artifacts_are_content_addressed_idempotent_and_owner_scoped(artifact_context):
    db, _, _, store = artifact_context
    _start_run(db)
    metrics = b'{"loss":0.12,"samples":128}'
    report = b'{"status":"passed","scope":"offline-analysis"}'

    first = register_analysis_run_artifact(
        db, store, run_id="run-1", actor_id="worker-1",
        artifact_role="metrics_json", content=metrics,
        schema_version="metrics-v1", media_type="application/json",
        metadata={"producer": "test-worker"},
    )
    db.commit()
    duplicate = register_analysis_run_artifact(
        db, store, run_id="run-1", actor_id="worker-1",
        artifact_role="metrics_json", content=metrics,
        schema_version="metrics-v1", media_type="application/json",
        metadata={"producer": "test-worker"},
    )
    assert duplicate.artifact_id == first.artifact_id

    second = register_analysis_run_artifact(
        db, store, run_id="run-1", actor_id="worker-1",
        artifact_role="validation_report_json", content=report,
        schema_version="report-v1", media_type="application/json",
    )
    db.commit()

    artifacts = list_owned_analysis_run_artifacts(
        db, run_id="run-1", owner_user_id="owner-1",
    )
    assert {item.artifact_role for item in artifacts} == {
        "metrics_json", "validation_report_json",
    }
    loaded, content = read_owned_analysis_run_artifact(
        db, store, artifact_id=first.artifact_id, owner_user_id="owner-1",
    )
    assert loaded.sha256 == hashlib.sha256(metrics).hexdigest()
    assert content == metrics
    with pytest.raises(AnalysisRunArtifactError, match="不属于当前用户"):
        list_owned_analysis_run_artifacts(
            db, run_id="run-1", owner_user_id="other-user",
        )
    with pytest.raises(AnalysisRunArtifactError, match="不属于当前用户"):
        read_owned_analysis_run_artifact(
            db, store, artifact_id=second.artifact_id, owner_user_id="other-user",
        )


def test_completion_requires_metrics_and_validation_report(artifact_context):
    db, _, _, store = artifact_context
    _start_run(db)
    with pytest.raises(AnalysisRunLifecycleError, match="缺少完成验收所需结果产物"):
        append_analysis_run_event(
            db, run_id="run-1", actor_id="worker-1", to_status="completed",
        )
    db.rollback()

    register_analysis_run_artifact(
        db, store, run_id="run-1", actor_id="worker-1",
        artifact_role="metrics_json", content=b'{"loss":0.1}',
        schema_version="metrics-v1",
    )
    register_analysis_run_artifact(
        db, store, run_id="run-1", actor_id="worker-1",
        artifact_role="validation_report_json", content=b'{"status":"passed"}',
        schema_version="report-v1",
    )
    db.commit()
    completed = append_analysis_run_event(
        db, run_id="run-1", actor_id="worker-1", to_status="completed",
    )
    assert completed["to_status"] == "completed"


def test_artifact_registration_requires_running_state_and_valid_json(artifact_context):
    db, _, _, store = artifact_context
    with pytest.raises(AnalysisRunArtifactError, match="running"):
        register_analysis_run_artifact(
            db, store, run_id="run-1", actor_id="worker-1",
            artifact_role="metrics_json", content=b'{"ok":true}',
            schema_version="metrics-v1",
        )
    _start_run(db)
    with pytest.raises(AnalysisRunArtifactError, match="有效 UTF-8 JSON"):
        register_analysis_run_artifact(
            db, store, run_id="run-1", actor_id="worker-1",
            artifact_role="metrics_json", content=b'not-json',
            schema_version="metrics-v1",
        )
    with pytest.raises(AnalysisRunArtifactError, match="角色"):
        register_analysis_run_artifact(
            db, store, run_id="run-1", actor_id="worker-1",
            artifact_role="executable", content=b'code',
            schema_version="artifact-v1",
        )


def test_artifact_database_rows_are_append_only(artifact_context):
    db, connection, _, store = artifact_context
    _start_run(db)
    artifact = register_analysis_run_artifact(
        db, store, run_id="run-1", actor_id="worker-1",
        artifact_role="stdout_log", content=b"worker started",
        schema_version="log-v1", media_type="text/plain",
    )
    db.commit()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            UPDATE muscle_parameter_analysis_run_artifacts
            SET metadata_json = '{"changed":true}' WHERE artifact_id = :id
        """), {"id": artifact.artifact_id})
    connection.rollback()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            DELETE FROM muscle_parameter_analysis_run_artifacts
            WHERE artifact_id = :id
        """), {"id": artifact.artifact_id})
    connection.rollback()

def test_orphan_object_audit_checks_both_directories_and_never_deletes(artifact_context):
    from datetime import datetime, timedelta, timezone
    import os

    from app.ai.muscle_analysis_orphan_object_audit import (
        audit_unreferenced_content_objects,
    )

    db, connection, _, store = artifact_context
    connection.execute(text(
        "CREATE TABLE muscle_experimental_data_files (storage_key VARCHAR(512) NOT NULL)"
    ))
    connection.execute(text(
        "INSERT INTO muscle_parameter_analysis_run_artifacts "
        "(artifact_id, run_id, artifact_role, schema_version, storage_key, sha256, "
        "byte_length, media_type, metadata_json, created_by_actor_id, created_at) "
        "VALUES ('artifact-ref', 'run-1', 'stdout_log', 'v1', :key, :sha, 4, "
        "'text/plain', '{}', 'worker-1', CURRENT_TIMESTAMP)"
    ), {"key": "placeholder", "sha": "a" * 64})
    db.commit()

    referenced_experimental = b"referenced experimental data"
    referenced_artifact = b"referenced analysis output"
    orphan = b"orphaned object"
    recent_orphan = b"recent object"
    keys = [store.put(value)[1] for value in (
        referenced_experimental, referenced_artifact, orphan, recent_orphan
    )]
    connection.execute(
        text("INSERT INTO muscle_experimental_data_files (storage_key) VALUES (:key)"),
        {"key": keys[0]},
    )
    connection.execute(
        text("UPDATE muscle_parameter_analysis_run_artifacts SET storage_key=:key "
             "WHERE artifact_id='artifact-ref'"),
        {"key": keys[1]},
    )
    connection.commit()

    old_time = (datetime.now(timezone.utc) - timedelta(days=8)).timestamp()
    os.utime(store.root / keys[0], (old_time, old_time))
    os.utime(store.root / keys[1], (old_time, old_time))
    os.utime(store.root / keys[2], (old_time, old_time))

    report = audit_unreferenced_content_objects(
        db, store, grace_seconds=7 * 24 * 60 * 60,
    )
    assert report["mode"] == "read_only_audit"
    assert report["deletion_performed"] is False
    assert report["deletion_enabled"] is False
    assert report["candidate_count"] == 1
    assert report["candidates"][0]["storage_key"] == keys[2]
    assert (store.root / keys[2]).read_bytes() == orphan
    assert (store.root / keys[3]).read_bytes() == recent_orphan


def test_orphan_object_audit_rejects_short_grace_period(artifact_context):
    from app.ai.muscle_analysis_orphan_object_audit import (
        audit_unreferenced_content_objects,
    )

    db, _, _, store = artifact_context
    with pytest.raises(ValueError, match="不得少于 7 天"):
        audit_unreferenced_content_objects(db, store, grace_seconds=60)

