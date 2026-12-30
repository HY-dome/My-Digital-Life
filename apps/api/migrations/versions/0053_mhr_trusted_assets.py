"""Add immutable, content-addressed MHR trusted asset versions."""
from alembic import op
import sqlalchemy as sa

revision = "0053_mhr_trusted_assets"
down_revision = "0052_mhr_runtime_audit_events"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mhr_trusted_assets",
        sa.Column("asset_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("asset_kind", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("media_type", sa.String(length=128), nullable=False),
        sa.Column("storage_key", sa.String(length=128), nullable=False, unique=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("uploaded_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "asset_kind", "revision", name="uq_mhr_trusted_asset_revision"),
        sa.UniqueConstraint("entity_id", "asset_kind", "sha256", name="uq_mhr_trusted_asset_digest"),
        sa.CheckConstraint("asset_kind IN ('source_model', 'reference_pose', 'target_rig', 'metadata')", name="ck_mhr_trusted_asset_kind"),
        sa.CheckConstraint("status IN ('active', 'superseded', 'revoked')", name="ck_mhr_trusted_asset_status"),
        sa.CheckConstraint("revision >= 1", name="ck_mhr_trusted_asset_revision"),
        sa.CheckConstraint("byte_size > 0 AND byte_size <= 104857600", name="ck_mhr_trusted_asset_size"),
        sa.CheckConstraint("length(sha256) = 64", name="ck_mhr_trusted_asset_sha256"),
    )
    op.create_index(
        "ix_mhr_trusted_assets_entity_kind_status",
        "mhr_trusted_assets",
        ["entity_id", "asset_kind", "status"],
    )


def downgrade():
    op.drop_index("ix_mhr_trusted_assets_entity_kind_status", table_name="mhr_trusted_assets")
    op.drop_table("mhr_trusted_assets")
