"""SQLite and PostgreSQL migration checks for append-only file access audit."""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0061_muscle_experimental_data_access_audit.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("muscle_experimental_data_access_audit", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sqlite_access_events_are_append_only_and_downgrade_is_clean():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE lives (entity_id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE users (user_id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE muscle_experimental_datasets (dataset_id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE muscle_experimental_data_files (file_id TEXT PRIMARY KEY)"))
        connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
        connection.execute(text("INSERT INTO users VALUES ('user-1')"))
        connection.execute(text("INSERT INTO muscle_experimental_datasets VALUES ('dataset-1')"))
        connection.execute(text("INSERT INTO muscle_experimental_data_files VALUES ('file-1')"))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.execute(text("""
            INSERT INTO muscle_experimental_data_access_events (
                event_id, entity_id, dataset_id, file_id, actor_user_id, action,
                file_sha256, byte_length, details_json, created_at
            ) VALUES (
                'event-1', 'life-1', 'dataset-1', 'file-1', 'user-1',
                'file_downloaded', :sha, 10, '{}', CURRENT_TIMESTAMP
            )
        """), {"sha": "a" * 64})
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experimental_data_access_events
                SET action='file_listed' WHERE event_id='event-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                DELETE FROM muscle_experimental_data_access_events WHERE event_id='event-1'
            """))
        migration.downgrade()
        assert connection.execute(text("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='muscle_experimental_data_access_events'
        """)).first() is None
    engine.dispose()


def test_postgresql_migration_declares_append_only_trigger():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "BEFORE UPDATE OR DELETE ON muscle_experimental_data_access_events" in source
    assert "reject_muscle_data_access_event_mutation" in source
    assert "ondelete=\"RESTRICT\"" in source
