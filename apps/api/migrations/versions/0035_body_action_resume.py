"""Add resumable body action execution states and checkpoint."""

from alembic import op
import sqlalchemy as sa

revision = "0035_body_action_resume"
down_revision = "0034_body_action_safety"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("body_action_plans") as batch_op:
        batch_op.drop_constraint("ck_body_action_plan_status", type_="check")
        batch_op.create_check_constraint(
            "ck_body_action_plan_status",
            "status IN ('pending', 'approved', 'rejected', 'executed', 'blocked', 'running', 'paused', 'cancelled', 'failed')",
        )
        batch_op.add_column(sa.Column("execution_step", sa.Integer(), nullable=False, server_default="0"))
        batch_op.create_check_constraint("ck_body_action_plan_execution_step", "execution_step >= 0 AND execution_step <= 20")


def downgrade() -> None:
    with op.batch_alter_table("body_action_plans") as batch_op:
        batch_op.drop_constraint("ck_body_action_plan_execution_step", type_="check")
        batch_op.drop_column("execution_step")
        batch_op.drop_constraint("ck_body_action_plan_status", type_="check")
        batch_op.create_check_constraint(
            "ck_body_action_plan_status",
            "status IN ('pending', 'approved', 'rejected', 'executed', 'blocked')",
        )
