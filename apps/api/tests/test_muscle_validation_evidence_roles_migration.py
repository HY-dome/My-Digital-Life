"""Migration checks for validation evidence role expansion."""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0062_muscle_validation_code_evidence_roles.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location("muscle_validation_code_evidence_roles", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sqlite_accepts_analysis_code_and_dependency_lock_roles():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE muscle_parameter_validation_files (
                validation_id TEXT NOT NULL,
                file_id TEXT NOT NULL,
                evidence_role VARCHAR(24) NOT NULL,
                created_at DATETIME NOT NULL,
                CONSTRAINT ck_muscle_validation_file_role
                CHECK (evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration')),
                PRIMARY KEY (validation_id, file_id, evidence_role)
            )
        """))
        migration = _migration()
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.execute(text("""
            INSERT INTO muscle_parameter_validation_files
            VALUES ('v1', 'f1', 'analysis_code', CURRENT_TIMESTAMP)
        """))
        connection.execute(text("""
            INSERT INTO muscle_parameter_validation_files
            VALUES ('v1', 'f2', 'dependency_lock', CURRENT_TIMESTAMP)
        """))
        with pytest.raises(RuntimeError, match="Cannot downgrade"):
            migration.downgrade()
    engine.dispose()


def test_postgresql_migration_replaces_named_role_constraint():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert source.count("ck_muscle_validation_file_role") >= 4
    assert "'analysis_code', 'dependency_lock'" in source
    assert "Cannot downgrade while code/lock evidence links exist" in source
