import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "0054_mhr_mapping_review_trusted_assets.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "mhr_mapping_review_trusted_assets_migration", MIGRATION_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _insert_review(connection, review_id, source_asset_id=None):
    connection.execute(text("""
        INSERT INTO mhr_mapping_reviews (
            review_id, entity_id, model_family, document_revision, decision,
            mapping_document_json, mapping_document_sha256, source_model_sha256,
            source_reference_pose_sha256, target_rig_sha256, metadata_revision,
            submitted_by, created_at, source_model_asset_id,
            reference_pose_asset_id, target_rig_asset_id, metadata_asset_id
        ) VALUES (
            :review_id, 'life-1', 'MHR v1.2.2', 1, 'pending',
            '{}', :digest, :digest, :digest, :digest, 'metadata-v1',
            'owner-1', CURRENT_TIMESTAMP, :source_asset_id, NULL, NULL, NULL
        )
    """), {"review_id": review_id, "digest": "a" * 64, "source_asset_id": source_asset_id})


def test_sqlite_trusted_asset_bindings_enforce_reference_and_immutability():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE lives (entity_id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE users (user_id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
        connection.execute(text("INSERT INTO users VALUES ('owner-1')"))
        connection.execute(text("""
            CREATE TABLE mhr_trusted_assets (
                asset_id VARCHAR(36) PRIMARY KEY
            )
        """))
        connection.execute(text("""
            CREATE TABLE mhr_mapping_reviews (
                review_id VARCHAR(36) PRIMARY KEY,
                entity_id VARCHAR(36) NOT NULL,
                model_family VARCHAR(256) NOT NULL,
                document_revision INTEGER NOT NULL,
                decision VARCHAR(16) NOT NULL,
                mapping_document_json TEXT NOT NULL,
                mapping_document_sha256 VARCHAR(64) NOT NULL,
                source_model_sha256 VARCHAR(64) NOT NULL,
                source_reference_pose_sha256 VARCHAR(64) NOT NULL,
                target_rig_sha256 VARCHAR(64) NOT NULL,
                metadata_revision VARCHAR(128) NOT NULL,
                submitted_by VARCHAR(36) NOT NULL,
                created_at DATETIME NOT NULL
            )
        """))
        connection.execute(text("INSERT INTO mhr_trusted_assets VALUES ('asset-1')"))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        # Historical review rows with all nullable asset references remain valid.
        _insert_review(connection, "legacy-review")
        _insert_review(connection, "review-1", "asset-1")
        with pytest.raises(IntegrityError):
            _insert_review(connection, "review-missing", "missing-asset")
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE mhr_mapping_reviews
                SET source_model_asset_id = NULL
                WHERE review_id = 'review-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM mhr_trusted_assets WHERE asset_id = 'asset-1'"))

        # Decision state can still change without touching immutable bindings.
        connection.execute(text("""
            UPDATE mhr_mapping_reviews SET decision = 'rejected'
            WHERE review_id = 'review-1'
        """))
        migration.downgrade()
    engine.dispose()


def test_postgresql_migration_installs_asset_binding_immutability_trigger():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "reject_mhr_mapping_review_asset_binding_mutation" in source
    assert "BEFORE UPDATE OF source_model_asset_id" in source
    assert "IS DISTINCT FROM NEW.metadata_asset_id" in source
