"""Bind muscle activation frames to the body pose used for calculation."""

from alembic import op
import sqlalchemy as sa

revision = "0040_muscle_activation_pose_revision"
down_revision = "0039_merge_body_goal_muscle_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("muscle_activation_frames") as batch_op:
        batch_op.add_column(sa.Column("body_pose_revision", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("muscle_activation_frames") as batch_op:
        batch_op.drop_column("body_pose_revision")
