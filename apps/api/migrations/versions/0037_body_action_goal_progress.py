"""Link reviewed sandbox body actions to owner-selected goal progress."""

from alembic import op
import sqlalchemy as sa

revision = "0037_body_action_goal_progress"
down_revision = "0036_agent_prop_outcomes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("body_action_plans") as batch_op:
        batch_op.add_column(sa.Column("goal_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_body_action_plans_goal_id_goals",
            "goals",
            ["goal_id"],
            ["goal_id"],
            ondelete="SET NULL",
        )
    op.create_index(
        "ix_body_action_plans_goal_status",
        "body_action_plans",
        ["goal_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_body_action_plans_goal_status", table_name="body_action_plans")
    with op.batch_alter_table("body_action_plans") as batch_op:
        batch_op.drop_constraint("fk_body_action_plans_goal_id_goals", type_="foreignkey")
        batch_op.drop_column("goal_id")
