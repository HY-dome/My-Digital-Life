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
    / "0049_mhr_mapping_reviews.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "mhr_mapping_reviews_migration", MIGRATION_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sqlite_mhr_review_migration_installs_append_only_event_triggers():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE users (user_id VARCHAR(36) PRIMARY KEY)"
        ))
        connection.execute(text(
            "CREATE TABLE lives (entity_id VARCHAR(36) PRIMARY KEY)"
        ))
        connection.execute(text("INSERT INTO users (user_id) VALUES ('owner-1')"))
        connection.execute(text("INSERT INTO lives (entity_id) VALUES ('life-1')"))

        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        connection.execute(text("""
            INSERT INTO mhr_mapping_reviews (
                review_id, entity_id, model_family, document_revision, decision,
                mapping_document_json, mapping_document_sha256, source_model_sha256,
                source_reference_pose_sha256, target_rig_sha256, metadata_revision,
                submitted_by, created_at
            ) VALUES (
                'review-1', 'life-1', 'MHR v1.2.2', 1, 'pending',
                '{}', :digest, :digest, :digest, :digest, 'metadata-v1',
                'owner-1', CURRENT_TIMESTAMP
            )
        """), {"digest": "a" * 64})
        connection.execute(text("""
            INSERT INTO mhr_mapping_review_events (
                event_id, review_id, event_sequence, event_type,
                actor_user_id, note, created_at
            ) VALUES (
                'event-1', 'review-1', 1, 'submitted',
                'owner-1', '', CURRENT_TIMESTAMP
            )
        """))

        with pytest.raises(IntegrityError):
            connection.execute(text(
                "UPDATE mhr_mapping_review_events SET note = 'tampered' "
                "WHERE event_id = 'event-1'"
            ))

        with pytest.raises(IntegrityError):
            connection.execute(text(
                "DELETE FROM mhr_mapping_review_events WHERE event_id = 'event-1'"
            ))

        #审核决策允许通过受控服务改变，但原始映射证据不可覆盖。
        connection.execute(text(
            "UPDATE mhr_mapping_reviews SET decision = 'rejected' "
            "WHERE review_id = 'review-1'"
        ))
        with pytest.raises(IntegrityError):
            connection.execute(text(
                "UPDATE mhr_mapping_reviews SET mapping_document_json = '{\\"tampered\\":true}' "
                "WHERE review_id = 'review-1'"
            ))
        with pytest.raises(IntegrityError):
            connection.execute(text(
                "DELETE FROM mhr_mapping_reviews WHERE review_id = 'review-1'"
            ))

        migration.downgrade()

    engine.dispose()



def test_postgresql_append_only_trigger_uses_tagged_dollar_quote():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "RETURNS trigger AS $mhr$" in source
    assert "$mhr$ LANGUAGE plpgsql" in source
