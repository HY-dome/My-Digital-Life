import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

MIGRATION = Path(__file__).parents[1] / "migrations" / "versions" / "0056_mhr_rig_review_binding.py"


def test_sqlite_mhr_rig_binding_requires_complete_existing_references_and_is_immutable():
    spec = importlib.util.spec_from_file_location("mhr_rig_review_binding_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE body_rigs (
                rig_id VARCHAR(36) PRIMARY KEY,
                entity_id VARCHAR(36) NOT NULL
            )
        """))
        conn.execute(text("CREATE TABLE mhr_mapping_reviews (review_id VARCHAR(36) PRIMARY KEY, entity_id VARCHAR(36))"))
        conn.execute(text("CREATE TABLE mhr_review_credentials (credential_id VARCHAR(36) PRIMARY KEY, review_id VARCHAR(36), entity_id VARCHAR(36))"))
        conn.execute(text("CREATE TABLE mhr_trusted_assets (asset_id VARCHAR(36) PRIMARY KEY, entity_id VARCHAR(36), asset_kind VARCHAR(32))"))
        conn.execute(text("INSERT INTO body_rigs (rig_id, entity_id) VALUES ('rig-1', 'life-1')"))
        conn.execute(text("INSERT INTO mhr_mapping_reviews VALUES ('review-1', 'life-1')"))
        conn.execute(text("INSERT INTO mhr_review_credentials VALUES ('credential-1', 'review-1', 'life-1')"))
        conn.execute(text("INSERT INTO mhr_trusted_assets VALUES ('asset-1', 'life-1', 'target_rig')"))
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()

        with pytest.raises(IntegrityError):
            conn.execute(text("UPDATE body_rigs SET mapping_credential_id='credential-1' WHERE rig_id='rig-1'"))
        with pytest.raises(IntegrityError):
            conn.execute(text("""
                UPDATE body_rigs SET mapping_review_id='review-1',
                    mapping_credential_id='credential-1', target_rig_asset_id='missing',
                    target_rig_asset_sha256=:sha, mapping_document_sha256=:sha,
                    rig_definition_sha256=:sha WHERE rig_id='rig-1'
            """), {"sha": "a" * 64})

        with pytest.raises(IntegrityError):
            conn.execute(text("""
                INSERT INTO body_rigs (
                    rig_id, entity_id, mapping_review_id, mapping_credential_id,
                    target_rig_asset_id, target_rig_asset_sha256,
                    mapping_document_sha256, rig_definition_sha256
                ) VALUES ('rig-invalid', 'life-1', 'review-1', 'missing',
                    'asset-1', :sha, :sha, :sha)
            """), {"sha": "b" * 64})

        conn.execute(text("""
            UPDATE body_rigs SET mapping_review_id='review-1',
                mapping_credential_id='credential-1', target_rig_asset_id='asset-1',
                target_rig_asset_sha256=:sha, mapping_document_sha256=:sha,
                rig_definition_sha256=:sha WHERE rig_id='rig-1'
        """), {"sha": "a" * 64})
        with pytest.raises(IntegrityError):
            conn.execute(text("UPDATE body_rigs SET mapping_review_id='review-2' WHERE rig_id='rig-1'"))
        with pytest.raises(IntegrityError):
            conn.execute(text("DELETE FROM mhr_review_credentials WHERE credential_id='credential-1'"))
        with pytest.raises(IntegrityError):
            conn.execute(text("DELETE FROM mhr_mapping_reviews WHERE review_id='review-1'"))
        with pytest.raises(IntegrityError):
            conn.execute(text("DELETE FROM mhr_trusted_assets WHERE asset_id='asset-1'"))
        module.downgrade()
    engine.dispose()
