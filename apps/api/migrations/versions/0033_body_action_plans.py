"""Persist owner-reviewed sandbox body action plans."""

from alembic import op
import sqlalchemy as sa

revision = "0033_body_action_plans"
down_revision = "0032_multi_joint_muscle_contributions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "body_action_plans",
        sa.Column("plan_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_pose_revision", sa.Integer(), nullable=False),
        sa.Column("plan_sha256", sa.String(length=64), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reviewed_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resulting_pose_revision", sa.Integer(), nullable=True),
        sa.Column("execution_result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'executed')", name="ck_body_action_plan_status"),
        sa.CheckConstraint("source_pose_revision >= 0", name="ck_body_action_plan_pose_revision"),
        sa.UniqueConstraint("entity_id", "plan_sha256", name="uq_body_action_plan_hash"),
    )
    op.create_index("ix_body_action_plans_entity_status", "body_action_plans", ["entity_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_body_action_plans_entity_status", table_name="body_action_plans")
    op.drop_table("body_action_plans")
