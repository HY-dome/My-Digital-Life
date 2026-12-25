"""Add append-only memory candidate decisions."""

from alembic import op
import sqlalchemy as sa

revision = "0010_memory_candidate_decisions"
down_revision = "0009_memory_consolidation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_candidate_decisions",
        sa.Column("decision_id", sa.String(length=36), primary_key=True),
        sa.Column("candidate_id", sa.String(length=36), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_memory_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("candidate_id", name="uq_memory_candidate_decision_once"),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_memory_candidate_decision"),
    )
    op.create_index("ix_memory_candidate_decisions_candidate_id", "memory_candidate_decisions", ["candidate_id"])
    op.create_index("ix_memory_candidate_decisions_entity_created", "memory_candidate_decisions", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_memory_candidate_decisions_entity_created", table_name="memory_candidate_decisions")
    op.drop_index("ix_memory_candidate_decisions_candidate_id", table_name="memory_candidate_decisions")
    op.drop_table("memory_candidate_decisions")
