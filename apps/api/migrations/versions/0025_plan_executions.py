"""Add owner-authorized plan execution lifecycle records."""

from alembic import op
import sqlalchemy as sa

revision = "0025_plan_executions"
down_revision = "0024_plan_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plan_executions",
        sa.Column("execution_id", sa.String(length=36), primary_key=True),
        sa.Column("plan_id", sa.String(length=36), sa.ForeignKey("plans.plan_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_by", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("current_step_id", sa.String(length=36), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("plan_id", name="uq_plan_execution_once"),
        sa.CheckConstraint("status IN ('running', 'completed', 'failed', 'cancelled')", name="ck_plan_execution_status"),
        sa.CheckConstraint("revision >= 1", name="ck_plan_execution_revision"),
    )
    op.create_index("ix_plan_executions_entity_started", "plan_executions", ["entity_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_plan_executions_entity_started", table_name="plan_executions")
    op.drop_table("plan_executions")
