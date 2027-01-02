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
    / "0051_mhr_runtime_credentials.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "mhr_runtime_credentials_migration", MIGRATION_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _create_minimal_parents(connection):
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("CREATE TABLE lives (entity_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE simulation_sessions (simulation_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE body_rigs (rig_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
    connection.execute(text("INSERT INTO simulation_sessions VALUES ('sim-1')"))
    connection.execute(text("INSERT INTO body_rigs VALUES ('rig-1')"))


def test_runtime_credentials_migration_creates_scoped_principal_key_and_nonce_tables():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        _create_minimal_parents(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        tables = set(inspect(connection).get_table_names())
        assert {"mhr_runtime_principals", "mhr_runtime_keys", "mhr_runtime_nonces"} <= tables

        connection.execute(text("""
            INSERT INTO mhr_runtime_principals (
                runtime_id, entity_id, simulation_id, rig_id, scopes,
                status, created_at
            ) VALUES (
                'runtime-1', 'life-1', 'sim-1', 'rig-1',
                '["pose_frame:write"]', 'active', :now
            )
        """), {"now": now})
        fingerprint = "a" * 64
        connection.execute(text("""
            INSERT INTO mhr_runtime_keys (
                key_record_id, runtime_id, key_id, secret_fingerprint, status, created_at
            ) VALUES ('key-record-1', 'runtime-1', 'key-v1', :fingerprint, 'active', :now)
        """), {"fingerprint": fingerprint, "now": now})

        nonce_values = {
            "nonce_record_id": "nonce-record-1",
            "runtime_id": "runtime-1",
            "key_id": "key-v1",
            "nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
            "request_sha256": "b" * 64,
            "created_at": now,
            "expires_at": now + timedelta(minutes=10),
        }
        connection.execute(text("""
            INSERT INTO mhr_runtime_nonces (
                nonce_record_id, runtime_id, key_id, nonce, request_sha256,
                created_at, expires_at
            ) VALUES (
                :nonce_record_id, :runtime_id, :key_id, :nonce, :request_sha256,
                :created_at, :expires_at
            )
        """), nonce_values)

        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO mhr_runtime_nonces (
                    nonce_record_id, runtime_id, key_id, nonce, request_sha256,
                    created_at, expires_at
                ) VALUES (
                    'nonce-record-2', 'runtime-1', 'key-v1',
                    'MDEyMzQ1Njc4OWFiY2RlZg', :request_sha256,
                    :created_at, :expires_at
                )
            """), {
                "request_sha256": "c" * 64,
                "created_at": now,
                "expires_at": now + timedelta(minutes=10),
            })

        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO mhr_runtime_keys (
                    key_record_id, runtime_id, key_id, secret_fingerprint, status, created_at
                ) VALUES ('key-record-2', 'runtime-1', 'key-v1', :fingerprint, 'active', :now)
            """), {"fingerprint": fingerprint, "now": now})

        # 同一 Runtime 可以保留旧/新 key_id，以支持轮换重叠窗口。
        connection.execute(text("""
            INSERT INTO mhr_runtime_keys (
                key_record_id, runtime_id, key_id, secret_fingerprint, status, created_at
            ) VALUES ('key-record-3', 'runtime-1', 'key-v2', :fingerprint, 'active', :now)
        """), {"fingerprint": "d" * 64, "now": now})

        # 数据库只存 fingerprint，绝不存 HMAC 明文密钥。
        key_columns = {column["name"] for column in inspect(connection).get_columns("mhr_runtime_keys")}
        assert "secret_fingerprint" in key_columns
        assert "secret" not in key_columns
        assert "secret_base64" not in key_columns

        migration.downgrade()
    engine.dispose()


def test_runtime_principal_and_key_status_constraints_reject_unknown_values():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as connection:
        _create_minimal_parents(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO mhr_runtime_principals (
                    runtime_id, entity_id, simulation_id, rig_id, scopes, status, created_at
                ) VALUES ('runtime-bad', 'life-1', 'sim-1', 'rig-1', '[]', 'enabled', :now)
            """), {"now": now})
        migration.downgrade()
    engine.dispose()
