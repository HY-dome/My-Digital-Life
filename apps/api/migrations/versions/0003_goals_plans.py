"""Add persistent goals and draft plans."""

from alembic import op
import sqlalchemy as sa

revision = "0003_goals_plans"
down_revision = "0002_memory_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "goals",
        sa.Column("goal_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="user_directed"),
        sa.Column("priority", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="proposed"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="user"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("context", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("priority >= 0 AND priority <= 1", name="ck_goal_priority"),
        sa.CheckConstraint("progress >= 0 AND progress <= 1", name="ck_goal_progress"),
        sa.CheckConstraint("status IN ('proposed', 'active', 'paused', 'completed', 'abandoned')", name="ck_goal_status"),
    )
    op.create_index("ix_goals_entity_status_priority", "goals", ["entity_id", "status", "priority"])

    op.create_table(
        "plans",
        sa.Column("plan_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("goal_id", sa.String(length=36), sa.ForeignKey("goals.goal_id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("approval_required", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_plan_confidence"),
        sa.CheckConstraint("status IN ('draft', 'awaiting_approval', 'approved', 'running', 'completed', 'failed', 'cancelled')", name="ck_plan_status"),
    )
    op.create_index("ix_plans_entity_status_created", "plans", ["entity_id", "status", "created_at"])

    op.create_table(
        "plan_steps",
        sa.Column("step_id", sa.String(length=36), primary_key=True),
        sa.Column("plan_id", sa.String(length=36), sa.ForeignKey("plans.plan_id", ondelete="CASCADE"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("parameters", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("plan_id", "ordinal", name="uq_plan_step_ordinal"),
        sa.CheckConstraint("ordinal >= 0", name="ck_plan_step_ordinal"),
        sa.CheckConstraint("status IN ('pending', 'ready', 'running', 'completed', 'failed', 'skipped')", name="ck_plan_step_status"),
    )


def downgrade() -> None:
    op.drop_table("plan_steps")
    op.drop_index("ix_plans_entity_status_created", table_name="plans")
    op.drop_table("plans")
    op.drop_index("ix_goals_entity_status_priority", table_name="goals")
    op.drop_table("goals")
