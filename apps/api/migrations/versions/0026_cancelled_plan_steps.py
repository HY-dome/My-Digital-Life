"""Allow a running plan step to be explicitly cancelled by emergency stop."""

from alembic import op

revision = "0026_cancelled_plan_steps"
down_revision = "0025_plan_executions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("plan_steps") as batch_op:
        batch_op.drop_constraint("ck_plan_step_status", type_="check")
        batch_op.create_check_constraint(
            "ck_plan_step_status",
            "status IN ('pending', 'ready', 'running', 'completed', 'failed', 'skipped', 'cancelled')",
        )


def downgrade() -> None:
    with op.batch_alter_table("plan_steps") as batch_op:
        batch_op.drop_constraint("ck_plan_step_status", type_="check")
        batch_op.create_check_constraint(
            "ck_plan_step_status",
            "status IN ('pending', 'ready', 'running', 'completed', 'failed', 'skipped')",
        )
