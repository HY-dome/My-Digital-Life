"""Persist optional skeletal guide points for muscle paths."""

from alembic import op
import sqlalchemy as sa

revision = "0031_muscle_path_guide_points"
down_revision = "0030_muscle_moment_arm_mode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.add_column(
            sa.Column(
                "via_points",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch.alter_column("via_points", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.drop_column("via_points")
