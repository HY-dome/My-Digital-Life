"""Add scoped MHR Runtime principals, key versions and replay nonces."""

from alembic import op
import sqlalchemy as sa

revision = "0051_mhr_runtime_credentials"
down_revision = "0050_mhr_reviewer_revocation_reason"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mhr_runtime_principals",
        sa.Column("runtime_id", sa.String(length=128), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_runtime_principal_status"),
    )
    op.create_index(
        "ix_mhr_runtime_principals_scope_status",
        "mhr_runtime_principals",
        ["entity_id", "simulation_id", "rig_id", "status"],
    )

    op.create_table(
        "mhr_runtime_keys",
        sa.Column("key_record_id", sa.String(length=36), primary_key=True),
        sa.Column("runtime_id", sa.String(length=128), sa.ForeignKey("mhr_runtime_principals.runtime_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("key_id", sa.String(length=128), nullable=False),
        sa.Column("secret_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("runtime_id", "key_id", name="uq_mhr_runtime_key_version"),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_runtime_key_status"),
        sa.CheckConstraint("length(secret_fingerprint) = 64", name="ck_mhr_runtime_key_fingerprint"),
    )
    op.create_index(
        "ix_mhr_runtime_keys_runtime_status",
        "mhr_runtime_keys",
        ["runtime_id", "status"],
    )

    op.create_table(
        "mhr_runtime_nonces",
        sa.Column("nonce_record_id", sa.String(length=36), primary_key=True),
        sa.Column("runtime_id", sa.String(length=128), sa.ForeignKey("mhr_runtime_principals.runtime_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("key_id", sa.String(length=128), nullable=False),
        sa.Column("nonce", sa.String(length=128), nullable=False),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("runtime_id", "nonce", name="uq_mhr_runtime_nonce_once"),
        sa.CheckConstraint("length(nonce) >= 22", name="ck_mhr_runtime_nonce_length"),
        sa.CheckConstraint("expires_at > created_at", name="ck_mhr_runtime_nonce_expiry"),
    )
    op.create_index("ix_mhr_runtime_nonces_expiry", "mhr_runtime_nonces", ["expires_at"])
    op.create_index(
        "ix_mhr_runtime_nonces_runtime_created",
        "mhr_runtime_nonces",
        ["runtime_id", "created_at"],
    )


def downgrade():
    op.drop_index("ix_mhr_runtime_nonces_runtime_created", table_name="mhr_runtime_nonces")
    op.drop_index("ix_mhr_runtime_nonces_expiry", table_name="mhr_runtime_nonces")
    op.drop_table("mhr_runtime_nonces")
    op.drop_index("ix_mhr_runtime_keys_runtime_status", table_name="mhr_runtime_keys")
    op.drop_table("mhr_runtime_keys")
    op.drop_index("ix_mhr_runtime_principals_scope_status", table_name="mhr_runtime_principals")
    op.drop_table("mhr_runtime_principals")
