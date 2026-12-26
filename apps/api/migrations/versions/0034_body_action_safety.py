"""Persist independent body action safety gate decisions."""

from alembic import op
import sqlalchemy as sa

revision = "0034_body_action_safety"
down_revision = "0033_body_action_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("body_action_plans") as batch_op:
        batch_op.drop_constraint("ck_body_action_plan_status", type_="check")
        batch_op.create_check_constraint(
            "ck_body_action_plan_status",
            "status IN ('pending', 'approved', 'rejected', 'executed', 'blocked')",
        )
        batch_op.add_column(sa.Column("safety_review", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("body_action_plans") as batch_op:
        batch_op.drop_column("safety_review")
        batch_op.drop_constraint("ck_body_action_plan_status", type_="check")
        batch_op.create_check_constraint(
            "ck_body_action_plan_status",
            "status IN ('pending', 'approved', 'rejected', 'executed')",
        )
