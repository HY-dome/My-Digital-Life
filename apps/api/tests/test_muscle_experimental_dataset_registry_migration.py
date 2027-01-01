"""SQLite migration checks for immutable muscle experimental dataset metadata."""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0059_muscle_experimental_dataset_registry.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("muscle_experimental_dataset_registry", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sqlite_dataset_and_file_identity_is_immutable_but_status_can_change():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE lives (entity_id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE users (user_id TEXT PRIMARY KEY)"))
        connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
        connection.execute(text("INSERT INTO users VALUES ('user-1')"))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        connection.execute(text("""
            INSERT INTO muscle_experimental_datasets (
                dataset_id, entity_id, owner_user_id, source_title, source_authors,
                source_doi, source_url, source_version, published_at, retrieved_at,
                license_identifier, license_url, license_review_status, ethics_statement,
                consent_statement, privacy_review_status, dataset_scope, target_muscles,
                measurement_modalities, source_manifest_json, manifest_sha256, status,
                created_at, updated_at
            ) VALUES (
                'dataset-1', 'life-1', 'user-1', 'Study A', '["Author A"]',
                '10.1234/example', 'https://example.org/data', 'v1', NULL, CURRENT_TIMESTAMP,
                'CC-BY-4.0', 'https://creativecommons.org/licenses/by/4.0/',
                'pending', 'No human subject data', 'Not applicable', 'pending',
                'lower limb muscle architecture', '["soleus"]', '["DTI"]',
                '{"files":[]}', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
                'draft', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
        """))
        connection.execute(text("""
            INSERT INTO muscle_experimental_data_files (
                file_id, ingested_by_user_id, dataset_id, original_filename, file_role, storage_key,
                sha256, byte_length, media_type, content_encoding, derived_from_file_id,
                processing_code_commit, processing_parameters_json, status, created_at
            ) VALUES (
                'file-1', 'user-1', 'dataset-1', 'raw.csv', 'raw_measurement', 'sha256/aa/file-1',
                'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
                128, 'text/csv', NULL, NULL, NULL, NULL, 'active', CURRENT_TIMESTAMP
            )
        """))
        connection.execute(text("""
            UPDATE muscle_experimental_datasets
            SET status='source_reviewed', license_review_status='approved'
            WHERE dataset_id='dataset-1'
        """))
        connection.execute(text("""
            UPDATE muscle_experimental_data_files SET status='restricted'
            WHERE file_id='file-1'
        """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experimental_datasets SET source_title='Tampered'
                WHERE dataset_id='dataset-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experimental_datasets SET created_at='2000-01-01'
                WHERE dataset_id='dataset-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experimental_data_files SET sha256=:sha
                WHERE file_id='file-1'
            """), {"sha": "c" * 64})
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experimental_data_files SET created_at='2000-01-01'
                WHERE file_id='file-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM muscle_experimental_data_files WHERE file_id='file-1'"))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM muscle_experimental_datasets WHERE dataset_id='dataset-1'"))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO muscle_experimental_data_files (
                    file_id, ingested_by_user_id, dataset_id, original_filename, file_role, storage_key,
                    sha256, byte_length, status, created_at
                ) VALUES (
                    'bad-file', 'user-1', 'dataset-1', 'empty.csv', 'raw_measurement', 'empty',
                    'dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd',
                    0, 'active', CURRENT_TIMESTAMP
                )
            """))
        migration.downgrade()
    engine.dispose()


def test_postgresql_migration_declares_identity_and_delete_guards():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "BEFORE DELETE ON muscle_experimental_datasets" in source
    assert "BEFORE UPDATE OR DELETE ON muscle_experimental_data_files" in source
    assert "IS DISTINCT FROM" in source
    assert "NEW.source_authors::text" in source
    assert "NEW.source_manifest_json::text" in source
    assert "NEW.created_at" in source
    assert "NEW.ingested_by_user_id" in source
    assert "NEW.processing_parameters_json::text" in source
    assert "ondelete=\"RESTRICT\"" in source
