"""Persist cognition cycles and proposal audit records."""

from alembic import op
import sqlalchemy as sa

revision = "0005_agent_audit"
down_revision = "0004_drive_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_cycles",
        sa.Column("cycle_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("context_snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("observations", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("outcome", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('running', 'completed', 'failed')", name="ck_agent_cycle_status"),
    )
    op.create_index("ix_agent_cycles_entity_created", "agent_cycles", ["entity_id", "started_at"])

    op.create_table(
        "agent_proposals",
        sa.Column("proposal_id", sa.String(length=36), primary_key=True),
        sa.Column("cycle_id", sa.String(length=36), sa.ForeignKey("agent_cycles.cycle_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="completed"),
        sa.Column("provider", sa.String(length=128), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("usage", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("proposal", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("review_status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("reviewed_by", sa.String(length=128), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("cycle_id", "ordinal", name="uq_agent_proposal_cycle_ordinal"),
        sa.CheckConstraint("ordinal >= 0", name="ck_agent_proposal_ordinal"),
        sa.CheckConstraint("status IN ('completed', 'failed')", name="ck_agent_proposal_status"),
        sa.CheckConstraint("review_status IN ('pending', 'approved', 'rejected', 'not_applicable')", name="ck_agent_proposal_review_status"),
    )
    op.create_index("ix_agent_proposals_entity_review", "agent_proposals", ["entity_id", "review_status"])


def downgrade() -> None:
    op.drop_index("ix_agent_proposals_entity_review", table_name="agent_proposals")
    op.drop_table("agent_proposals")
    op.drop_index("ix_agent_cycles_entity_created", table_name="agent_cycles")
    op.drop_table("agent_cycles")
