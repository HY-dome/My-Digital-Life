"""Persist independent body action safety gate decisions."""

from alembic import op
import sqlalchemy as sa

revision = "0034_body_action_safety"
down_revision = "0033_body_action_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_body_action_plan_status", "body_action_plans", type_="check")
    op.create_check_constraint(
        "ck_body_action_plan_status",
        "body_action_plans",
        "status IN ('pending', 'approved', 'rejected', 'executed', 'blocked')",
    )
    op.add_column("body_action_plans", sa.Column("safety_review", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("body_action_plans", "safety_review")
    op.drop_constraint("ck_body_action_plan_status", "body_action_plans", type_="check")
    op.create_check_constraint(
        "ck_body_action_plan_status",
        "body_action_plans",
        "status IN ('pending', 'approved', 'rejected', 'executed')",
    )
