"""分析运行生命周期状态机、SQLite 往返与哈希链完整性测试。"""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

MODULE_PATH = Path(__file__).parents[1] / "app" / "ai" / "muscle_parameter_analysis_run_lifecycle.py"
MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0065_muscle_analysis_run_events.py"
)


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


module = _load_module("muscle_parameter_analysis_run_lifecycle", MODULE_PATH)


def _database():
    engine = create_engine("sqlite://")
    connection = engine.connect()
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("""
        CREATE TABLE muscle_parameter_analysis_runs (
            run_id VARCHAR(36) PRIMARY KEY
        )
    """))
    connection.execute(text(
        "INSERT INTO muscle_parameter_analysis_runs (run_id) VALUES ('run-1')"
    ))
    connection.commit()

    migration = _load_module("muscle_analysis_run_events_for_lifecycle_test", MIGRATION_PATH)
    migration.op = Operations(MigrationContext.configure(connection))
    migration.upgrade()
    artifacts_migration = _load_module(
        "muscle_analysis_run_artifacts_for_lifecycle_test",
        Path(__file__).parents[1] / "migrations" / "versions"
        / "0066_muscle_analysis_run_artifacts.py",
    )
    artifacts_migration.op = Operations(MigrationContext.configure(connection))
    artifacts_migration.upgrade()
    return engine, connection, Session(bind=connection, expire_on_commit=False)


def test_only_forward_lifecycle_transitions_are_allowed():
    assert module.TRANSITIONS["prepared"] == {"queued"}
    assert module.TRANSITIONS["queued"] == {"running", "cancelled", "failed"}
    assert module.TRANSITIONS["running"] == {"completed", "failed", "cancelled"}
    assert module.TRANSITIONS["completed"] == set()
    assert module.TRANSITIONS["failed"] == set()
    assert module.TRANSITIONS["cancelled"] == set()


def test_event_hash_is_deterministic_and_order_independent():
    event = {
        "event_id": "event-1", "run_id": "run-1", "sequence": 1,
        "from_status": "prepared", "to_status": "queued",
        "actor_id": "worker", "reason": "scheduled",
        "previous_event_sha256": module.ZERO_SHA256,
        "created_at": "2027-01-02T00:00:00+00:00",
    }
    expected = module._event_sha256(event)
    assert module._event_sha256(dict(reversed(list(event.items())))) == expected
    assert module._event_sha256({**event, "to_status": "running"}) != expected


def test_sqlite_event_append_and_read_round_trip_normalizes_timestamp():
    engine, connection, db = _database()
    fixed_time = datetime(2027, 1, 2, 12, 30, tzinfo=timezone.utc)

    queued = module.append_analysis_run_event(
        db, run_id="run-1", actor_id="owner", to_status="queued",
        reason="submitted", now=fixed_time,
    )
    db.commit()
    running = module.append_analysis_run_event(
        db, run_id="run-1", actor_id="worker", to_status="running",
        reason="worker accepted", now=fixed_time,
    )
    db.commit()
    # 完成状态必须同时具备指标与验证报告两类验收产物。
    connection = db.connection()
    for role, artifact_id in (
        ("metrics_json", "artifact-metrics"),
        ("validation_report_json", "artifact-report"),
    ):
        connection.execute(text("""
            INSERT INTO muscle_parameter_analysis_run_artifacts
            (artifact_id, run_id, artifact_role, schema_version, storage_key,
             sha256, byte_length, media_type, metadata_json, created_by_actor_id, created_at)
            VALUES (:artifact_id, 'run-1', :role, 'test-v1', 'aa/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
                    :digest, 1, 'application/json', '{}', 'worker', CURRENT_TIMESTAMP)
        """), {"artifact_id": artifact_id, "role": role, "digest": "a" * 64})
    db.flush()
    completed = module.append_analysis_run_event(
        db, run_id="run-1", actor_id="worker", to_status="completed",
        reason="result verified", now=fixed_time,
    )
    db.commit()

    chain = module.read_analysis_run_event_chain(db, run_id="run-1")
    assert [event["to_status"] for event in chain] == [
        "queued", "running", "completed",
    ]
    assert [event["sequence"] for event in chain] == [1, 2, 3]
    assert chain[0]["event_sha256"] == queued["event_sha256"]
    assert chain[1]["event_sha256"] == running["event_sha256"]
    assert chain[2]["event_sha256"] == completed["event_sha256"]
    assert chain[0]["created_at"] == fixed_time.isoformat()

    db.close()
    connection.close()
    engine.dispose()


def test_append_fails_closed_when_prior_event_chain_is_tampered():
    engine, connection, db = _database()
    module.append_analysis_run_event(
        db, run_id="run-1", actor_id="owner", to_status="queued",
        reason="submitted",
    )
    db.commit()

    # 模拟拥有数据库写权限的维护者绕过常规追加保护篡改历史数据。
    connection.execute(text(
        "DROP TRIGGER trg_muscle_analysis_run_events_no_update"
    ))
    connection.execute(text("""
        UPDATE muscle_parameter_analysis_run_events
        SET reason = 'tampered' WHERE run_id = 'run-1' AND sequence = 1
    """))
    connection.commit()

    with pytest.raises(module.AnalysisRunLifecycleError, match="摘要校验失败"):
        module.append_analysis_run_event(
            db, run_id="run-1", actor_id="worker", to_status="running",
        )
    db.rollback()
    db.close()
    connection.close()
    engine.dispose()


def test_terminal_states_have_no_outgoing_transition():
    for status in ("completed", "failed", "cancelled"):
        assert module.TRANSITIONS[status] == set()
