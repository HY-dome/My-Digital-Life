"""Add signed MHR mapping review credentials."""
from alembic import op
import sqlalchemy as sa
revision = "0055_mhr_review_credentials"
down_revision = "0054_mhr_mapping_review_trusted_assets"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "mhr_review_credentials",
        sa.Column("credential_id", sa.String(36), primary_key=True),
        sa.Column("review_id", sa.String(36), sa.ForeignKey("mhr_mapping_reviews.review_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("key_id", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("signature", sa.String(43), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_review_credential_status"),
        sa.CheckConstraint("length(signature) = 43", name="ck_mhr_review_credential_signature"),
    )
    op.create_index("ix_mhr_review_credentials_entity_status", "mhr_review_credentials", ["entity_id", "status"])
    op.create_index("ix_mhr_review_credentials_review_status", "mhr_review_credentials", ["review_id", "status"])
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_mhr_review_credential_immutable
            BEFORE UPDATE OF credential_id, review_id, entity_id, key_id, payload_json,
                signature, issued_at, expires_at ON mhr_review_credentials
            BEGIN SELECT RAISE(ABORT, 'MHR review credential signed fields are immutable'); END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_mhr_review_credential_mutation()
            RETURNS trigger AS $mhr$
            BEGIN
                IF OLD.credential_id IS DISTINCT FROM NEW.credential_id
                    OR OLD.review_id IS DISTINCT FROM NEW.review_id
                    OR OLD.entity_id IS DISTINCT FROM NEW.entity_id
                    OR OLD.key_id IS DISTINCT FROM NEW.key_id
                    OR OLD.payload_json IS DISTINCT FROM NEW.payload_json
                    OR OLD.signature IS DISTINCT FROM NEW.signature
                    OR OLD.issued_at IS DISTINCT FROM NEW.issued_at
                    OR OLD.expires_at IS DISTINCT FROM NEW.expires_at THEN
                    RAISE EXCEPTION 'MHR review credential signed fields are immutable';
                END IF;
                RETURN NEW;
            END;
            $mhr$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_review_credential_immutable
            BEFORE UPDATE ON mhr_review_credentials
            FOR EACH ROW EXECUTE FUNCTION reject_mhr_review_credential_mutation()
        """)

def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_review_credential_immutable")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_review_credential_immutable ON mhr_review_credentials")
        op.execute("DROP FUNCTION IF EXISTS reject_mhr_review_credential_mutation()")
    op.drop_index("ix_mhr_review_credentials_review_status", table_name="mhr_review_credentials")
    op.drop_index("ix_mhr_review_credentials_entity_status", table_name="mhr_review_credentials")
    op.drop_table("mhr_review_credentials")
