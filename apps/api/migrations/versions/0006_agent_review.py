"""Add append-only human review decision records."""

from alembic import op
import sqlalchemy as sa

revision = "0006_agent_review"
down_revision = "0005_agent_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_proposal_reviews",
        sa.Column("review_id", sa.String(length=36), primary_key=True),
        sa.Column("proposal_id", sa.String(length=36), sa.ForeignKey("agent_proposals.proposal_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.String(length=128), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("proposal_id", name="uq_agent_proposal_review_once"),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_agent_proposal_review_decision"),
    )
    op.create_index(
        "ix_agent_proposal_reviews_entity_created",
        "agent_proposal_reviews",
        ["entity_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_proposal_reviews_entity_created", table_name="agent_proposal_reviews")
    op.drop_table("agent_proposal_reviews")
