"""SQLite integration checks for retained muscle calibration evidence."""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0058_muscle_calibration_evidence_protection.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("muscle_calibration_evidence_protection", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sqlite_retains_review_records_and_blocks_cascade_deletes():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE lives (entity_id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE body_rigs (rig_id TEXT PRIMARY KEY)"))
        connection.execute(text("""
            CREATE TABLE muscle_profiles (
                muscle_id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL REFERENCES lives(entity_id) ON DELETE CASCADE,
                rig_id TEXT NOT NULL REFERENCES body_rigs(rig_id) ON DELETE CASCADE
            )
        """))
        connection.execute(text("""
            CREATE TABLE muscle_parameter_calibration_reviews (
                calibration_id TEXT PRIMARY KEY,
                muscle_id TEXT NOT NULL REFERENCES muscle_profiles(muscle_id) ON DELETE CASCADE,
                entity_id TEXT NOT NULL REFERENCES lives(entity_id) ON DELETE CASCADE,
                decision TEXT NOT NULL, status TEXT NOT NULL,
                parameter_snapshot_sha256 TEXT NOT NULL, evidence_sha256 TEXT NOT NULL
            )
        """))
        connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
        connection.execute(text("INSERT INTO body_rigs VALUES ('rig-1')"))
        connection.execute(text("INSERT INTO muscle_profiles VALUES ('muscle-1', 'life-1', 'rig-1')"))
        connection.execute(text("""
            INSERT INTO muscle_parameter_calibration_reviews VALUES
            ('review-1', 'muscle-1', 'life-1', 'approved', 'active', 'snap-a', 'evidence-a')
        """))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM muscle_parameter_calibration_reviews WHERE calibration_id='review-1'"))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM muscle_profiles WHERE muscle_id='muscle-1'"))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM body_rigs WHERE rig_id='rig-1'"))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM lives WHERE entity_id='life-1'"))

        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO muscle_parameter_calibration_reviews VALUES
                ('review-duplicate', 'muscle-1', 'life-1', 'approved', 'active', 'snap-a', 'evidence-a')
            """))
        connection.execute(text("""
            UPDATE muscle_parameter_calibration_reviews SET status='revoked'
            WHERE calibration_id='review-1'
        """))
        connection.execute(text("""
            INSERT INTO muscle_parameter_calibration_reviews VALUES
            ('review-2', 'muscle-1', 'life-1', 'approved', 'active', 'snap-a', 'evidence-a')
        """))
        connection.execute(text("""
            INSERT INTO muscle_parameter_calibration_reviews VALUES
            ('review-3', 'muscle-1', 'life-1', 'rejected', 'active', 'snap-a', 'evidence-a')
        """))
        migration.downgrade()
    engine.dispose()


def test_postgresql_migration_declares_delete_guards_and_partial_unique_index():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "BEFORE DELETE ON muscle_parameter_calibration_reviews" in source
    assert "BEFORE DELETE ON muscle_profiles" in source
    assert "BEFORE DELETE ON lives" in source
    assert "postgresql_where=sa.text" in source
    assert "Duplicate active approved muscle calibration evidence exists" in source
