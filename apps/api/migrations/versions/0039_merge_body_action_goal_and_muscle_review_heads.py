"""Merge the body-action goal link and muscle review migration branches."""

revision = "0039_merge_body_goal_muscle_review"
down_revision = (
    "0037_body_action_goal_progress",
    "0038_muscle_parameter_review_events",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
