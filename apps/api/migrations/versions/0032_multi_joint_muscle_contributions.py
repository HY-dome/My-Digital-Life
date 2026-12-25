"""Persist multi-joint muscle targets and per-frame torque vectors."""

from alembic import op
import sqlalchemy as sa

revision = "0032_multi_joint_muscle_contributions"
down_revision = "0031_muscle_path_guide_points"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.add_column(
            sa.Column("joint_contributions", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )
        batch.alter_column("joint_contributions", server_default=None)
    with op.batch_alter_table("muscle_activation_frames") as batch:
        batch.add_column(
            sa.Column("joint_torque_vectors_nm", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )
        batch.alter_column("joint_torque_vectors_nm", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("muscle_activation_frames") as batch:
        batch.drop_column("joint_torque_vectors_nm")
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.drop_column("joint_contributions")
