"""肌肉参数验证审核审计迁移的追加式保护测试。"""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0063_muscle_validation_review_audit.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location("muscle_validation_review_audit", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _setup():
    engine = create_engine("sqlite://")
    connection = engine.connect()
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("CREATE TABLE users (user_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE muscle_parameter_validations (validation_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("INSERT INTO users VALUES ('reviewer')"))
    connection.execute(text("INSERT INTO muscle_parameter_validations VALUES ('validation-1')"))
    connection.commit()
    migration = _migration()
    migration.op = Operations(MigrationContext.configure(connection))
    migration.upgrade()
    return engine, connection, migration


def test_sqlite_audit_events_are_append_only():
    engine, connection, _ = _setup()
    connection.execute(text("""
        INSERT INTO muscle_parameter_validation_audit_events
        (event_id, validation_id, actor_user_id, event_type, from_status, to_status,
         reason, evidence_manifest_sha256, details_json, created_at)
        VALUES ('event-1', 'validation-1', 'reviewer', 'decision',
         'not_evaluated', 'failed', 'review reason', :digest, '{}', CURRENT_TIMESTAMP)
    """), {"digest": "a" * 64})
    connection.commit()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            UPDATE muscle_parameter_validation_audit_events
            SET reason = 'rewritten' WHERE event_id = 'event-1'
        """))
    connection.rollback()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            DELETE FROM muscle_parameter_validation_audit_events
            WHERE event_id = 'event-1'
        """))
    connection.rollback()
    assert connection.execute(text(
        "SELECT count(*) FROM muscle_parameter_validation_audit_events"
    )).scalar_one() == 1
    connection.close()
    engine.dispose()


def test_postgresql_audit_migration_declares_immutable_trigger():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "reject_muscle_validation_audit_mutation" in source
    assert "BEFORE UPDATE OR DELETE ON muscle_parameter_validation_audit_events" in source
