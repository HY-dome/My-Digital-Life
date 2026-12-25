"""Add durable memory records."""

from alembic import op
import sqlalchemy as sa

revision = "0002_memory_records"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_records",
        sa.Column("memory_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("memory_type", sa.String(length=24), nullable=False),
        sa.Column("memory_tier", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("importance", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("source", sa.String(length=128), nullable=False, server_default="user_or_agent"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("context", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("recall_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_recalled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("memory_type IN ('episodic', 'semantic', 'procedural', 'autobiographical')", name="ck_memory_type"),
        sa.CheckConstraint("memory_tier IN ('working', 'short_term', 'long_term')", name="ck_memory_tier"),
        sa.CheckConstraint("importance >= 0 AND importance <= 1", name="ck_memory_importance"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memory_confidence"),
        sa.CheckConstraint("occurred_at IS NULL OR expires_at IS NULL OR expires_at > occurred_at", name="ck_memory_expiry_after_occurrence"),
    )
    op.create_index("ix_memory_entity_tier_created", "memory_records", ["entity_id", "memory_tier", "created_at"])
    op.create_index("ix_memory_entity_kind", "memory_records", ["entity_id", "memory_type"])


def downgrade() -> None:
    op.drop_index("ix_memory_entity_kind", table_name="memory_records")
    op.drop_index("ix_memory_entity_tier_created", table_name="memory_records")
    op.drop_table("memory_records")
