"""Add source-grounded memory consolidation candidates."""

from alembic import op
import sqlalchemy as sa

revision = "0009_memory_consolidation"
down_revision = "0008_user_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_consolidation_candidates",
        sa.Column("candidate_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("memory_type", sa.String(length=24), nullable=False, server_default="semantic"),
        sa.Column("source_memory_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("evidence_count", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "fingerprint", name="uq_memory_candidate_entity_fingerprint"),
        sa.CheckConstraint("evidence_count >= 2", name="ck_memory_candidate_evidence_count"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memory_candidate_confidence"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_memory_candidate_status"),
    )
    op.create_index("ix_memory_candidates_entity_status", "memory_consolidation_candidates", ["entity_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_memory_candidates_entity_status", table_name="memory_consolidation_candidates")
    op.drop_table("memory_consolidation_candidates")
