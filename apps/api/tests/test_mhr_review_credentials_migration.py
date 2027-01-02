import importlib.util
from pathlib import Path
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

MIGRATION = Path(__file__).parents[1] / "migrations" / "versions" / "0055_mhr_review_credentials.py"

def test_sqlite_signed_credential_fields_are_immutable_but_status_can_be_revoked():
    spec = importlib.util.spec_from_file_location("mhr_review_credentials_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE lives (entity_id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE mhr_mapping_reviews (review_id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(text("INSERT INTO lives VALUES ('life-1')"))
        conn.execute(text("INSERT INTO mhr_mapping_reviews VALUES ('review-1')"))
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()
        conn.execute(text("""
            INSERT INTO mhr_review_credentials (
                credential_id, review_id, entity_id, key_id, payload_json, signature,
                status, issued_at, expires_at
            ) VALUES ('credential-1', 'review-1', 'life-1', 'key-1', '{}', :signature,
                'active', CURRENT_TIMESTAMP, datetime('now', '+1 day'))
        """), {"signature": "a" * 43})
        with pytest.raises(IntegrityError):
            conn.execute(text("UPDATE mhr_review_credentials SET payload_json = '{\"tampered\":true}'"))
        conn.execute(text("UPDATE mhr_review_credentials SET status='revoked', revoked_at=CURRENT_TIMESTAMP, revocation_reason='test'"))
        assert conn.scalar(text("SELECT status FROM mhr_review_credentials")) == "revoked"
        module.downgrade()
    engine.dispose()
