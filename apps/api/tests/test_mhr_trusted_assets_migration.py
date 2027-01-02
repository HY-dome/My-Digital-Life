import importlib.util
from datetime import datetime, timedelta, timezone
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
    / "0053_mhr_trusted_assets.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("mhr_trusted_assets_migration", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_trusted_asset_migration_constraints_and_indexes():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE lives (entity_id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE users (user_id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
        connection.execute(text("INSERT INTO users VALUES ('owner-1')"))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        assert "mhr_trusted_assets" in inspect(connection).get_table_names()
        columns = {column["name"] for column in inspect(connection).get_columns("mhr_trusted_assets")}
        assert {"asset_id", "entity_id", "asset_kind", "revision", "sha256", "storage_key", "uploaded_by"} <= columns
        values = {
            "asset_id": "asset-1", "entity_id": "life-1", "asset_kind": "source_model",
            "revision": 1, "sha256": "a" * 64, "byte_size": 5,
            "media_type": "model/test", "storage_key": "aa/" + "a" * 62,
            "status": "active", "uploaded_by": "owner-1", "created_at": now,
        }
        connection.execute(text("""
            INSERT INTO mhr_trusted_assets (
                asset_id, entity_id, asset_kind, revision, sha256, byte_size,
                media_type, storage_key, status, uploaded_by, created_at
            ) VALUES (
                :asset_id, :entity_id, :asset_kind, :revision, :sha256, :byte_size,
                :media_type, :storage_key, :status, :uploaded_by, :created_at
            )
        """), values)
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO mhr_trusted_assets (
                    asset_id, entity_id, asset_kind, revision, sha256, byte_size,
                    media_type, storage_key, status, uploaded_by, created_at
                ) VALUES (
                    'asset-2', 'life-1', 'source_model', 1, :sha256, 5,
                    'model/test', 'bb/' || :tail, 'active', 'owner-1', :created_at
                )
            """), {"sha256": "b" * 64, "tail": "b" * 62, "created_at": now})
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO mhr_trusted_assets (
                    asset_id, entity_id, asset_kind, revision, sha256, byte_size,
                    media_type, storage_key, status, uploaded_by, created_at
                ) VALUES (
                    'asset-3', 'life-1', 'script', 2, :sha256, 5,
                    'text/plain', 'cc/' || :tail, 'active', 'owner-1', :created_at
                )
            """), {"sha256": "c" * 64, "tail": "c" * 62, "created_at": now})
        migration.downgrade()
    engine.dispose()
