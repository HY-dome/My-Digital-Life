"""分析运行输入清单迁移的不可变性测试。"""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0064_muscle_analysis_run_manifests.py"
)


def _setup():
    engine = create_engine("sqlite://")
    connection = engine.connect()
    connection.execute(text("PRAGMA foreign_keys=ON"))
    connection.execute(text("CREATE TABLE users (user_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE lives (entity_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE muscle_parameter_validations (validation_id VARCHAR(36) PRIMARY KEY)"))
    connection.execute(text("INSERT INTO users VALUES ('owner')"))
    connection.execute(text("INSERT INTO lives VALUES ('life')"))
    connection.execute(text("INSERT INTO muscle_parameter_validations VALUES ('validation')"))
    connection.commit()
    spec = importlib.util.spec_from_file_location("muscle_analysis_run_manifests", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    module.op = Operations(MigrationContext.configure(connection))
    module.upgrade()
    return engine, connection


def test_sqlite_analysis_run_manifest_and_record_cannot_be_changed_or_deleted():
    engine, connection = _setup()
    connection.execute(text("""
        INSERT INTO muscle_parameter_analysis_runs
        (run_id, entity_id, validation_id, owner_user_id, status,
         manifest_schema_version, input_manifest_json, input_manifest_sha256,
         analysis_code_commit, dependency_lock_sha256, created_at)
        VALUES ('run', 'life', 'validation', 'owner', 'prepared',
         'muscle-analysis-input-manifest-v1', '{}', :digest,
         :commit, :lock, CURRENT_TIMESTAMP)
    """), {"digest": "a" * 64, "commit": "b" * 40, "lock": "c" * 64})
    connection.commit()
    with pytest.raises(IntegrityError):
        connection.execute(text("""
            UPDATE muscle_parameter_analysis_runs
            SET input_manifest_json = '{"changed": true}'
            WHERE run_id = 'run'
        """))
    connection.rollback()
    with pytest.raises(IntegrityError):
        connection.execute(text("DELETE FROM muscle_parameter_analysis_runs WHERE run_id = 'run'"))
    connection.rollback()
    assert connection.execute(text(
        "SELECT count(*) FROM muscle_parameter_analysis_runs"
    )).scalar_one() == 1
    connection.close()
    engine.dispose()


def test_postgresql_migration_declares_immutable_run_trigger():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "reject_muscle_analysis_run_mutation" in source
    assert "BEFORE UPDATE OR DELETE ON muscle_parameter_analysis_runs" in source
