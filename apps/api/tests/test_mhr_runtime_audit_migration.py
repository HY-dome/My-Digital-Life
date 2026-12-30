import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "0052_mhr_runtime_audit_events.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "mhr_runtime_audit_events_migration", MIGRATION_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_runtime_audit_migration_creates_append_only_event_table_and_indexes():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text(
            "CREATE TABLE mhr_runtime_principals (runtime_id VARCHAR(128) PRIMARY KEY)"
        ))
        connection.execute(text(
            "INSERT INTO mhr_runtime_principals VALUES ('runtime-1')"
        ))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        inspector = inspect(connection)
        assert "mhr_runtime_audit_events" in inspector.get_table_names()
        indexes = {item["name"] for item in inspector.get_indexes("mhr_runtime_audit_events")}
        assert {
            "ix_mhr_runtime_audit_runtime_created",
            "ix_mhr_runtime_audit_actor_created",
        } <= indexes

        connection.execute(text("""
            INSERT INTO mhr_runtime_audit_events (
                event_id, runtime_id, actor_type, actor_id, action, details, created_at
            ) VALUES (
                'event-1', 'runtime-1', 'system_provisioner',
                'bootstrap-operator', 'principal_registered', '{}', :now
            )
        """), {"now": now})

        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO mhr_runtime_audit_events (
                    event_id, runtime_id, actor_type, actor_id, action, details, created_at
                ) VALUES (
                    'event-bad', 'runtime-1', 'runtime_service',
                    'runtime-1', 'principal_registered', '{}', :now
                )
            """), {"now": now})

        migration.downgrade()
        assert "mhr_runtime_audit_events" not in inspect(connection).get_table_names()
    engine.dispose()
