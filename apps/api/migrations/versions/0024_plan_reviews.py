"""Add append-only owner review records for plans."""

from alembic import op
import sqlalchemy as sa

revision = "0024_plan_reviews"
down_revision = "0023_plan_cognition_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plan_reviews",
        sa.Column("review_id", sa.String(length=36), primary_key=True),
        sa.Column("plan_id", sa.String(length=36), sa.ForeignKey("plans.plan_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.String(length=128), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("plan_id", name="uq_plan_review_once"),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_plan_review_decision"),
    )
    op.create_index("ix_plan_reviews_entity_created", "plan_reviews", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_plan_reviews_entity_created", table_name="plan_reviews")
    op.drop_table("plan_reviews")
