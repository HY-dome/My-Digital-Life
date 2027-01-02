"""分析运行生命周期事件迁移的追加写入约束测试。"""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0065_muscle_analysis_run_events.py"
)


def _setup():
    engine = create_engine("sqlite://")
    connection = engine.connect()
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("CREATE TABLE muscle_parameter_analysis_runs (run_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("INSERT INTO muscle_parameter_analysis_runs VALUES ('run')"))
    connection.commit()
    spec = importlib.util.spec_from_file_location("muscle_analysis_run_events", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.op = Operations(MigrationContext.configure(connection))
    module.upgrade()
    return engine, connection


def _insert(connection):
    connection.execute(text("""
        INSERT INTO muscle_parameter_analysis_run_events
        (event_id, run_id, sequence, from_status, to_status, actor_id, reason,
         previous_event_sha256, event_sha256, created_at)
        VALUES ('event', 'run', 1, 'prepared', 'queued', 'owner', '',
                :previous, :digest, CURRENT_TIMESTAMP)
    """), {"previous": "0" * 64, "digest": "a" * 64})


def test_sqlite_run_events_are_append_only():
    engine, connection = _setup()
    _insert(connection)
    connection.commit()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            UPDATE muscle_parameter_analysis_run_events
            SET reason = 'tampered' WHERE event_id = 'event'
        """))
    connection.rollback()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            DELETE FROM muscle_parameter_analysis_run_events WHERE event_id = 'event'
        """))
    connection.rollback()
    assert connection.execute(text(
        "SELECT count(*) FROM muscle_parameter_analysis_run_events"
    )).scalar_one() == 1
    connection.close()
    engine.dispose()


def test_duplicate_event_sequence_is_rejected():
    engine, connection = _setup()
    _insert(connection)
    connection.commit()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            INSERT INTO muscle_parameter_analysis_run_events
            (event_id, run_id, sequence, from_status, to_status, actor_id, reason,
             previous_event_sha256, event_sha256, created_at)
            VALUES ('event-2', 'run', 1, 'prepared', 'queued', 'owner', '',
                    :previous, :digest, CURRENT_TIMESTAMP)
        """), {"previous": "0" * 64, "digest": "b" * 64})
    connection.rollback()
    connection.close()
    engine.dispose()


def test_postgresql_migration_declares_immutable_event_trigger():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "reject_muscle_analysis_run_event_mutation" in source
    assert "BEFORE UPDATE OR DELETE ON muscle_parameter_analysis_run_events" in source
