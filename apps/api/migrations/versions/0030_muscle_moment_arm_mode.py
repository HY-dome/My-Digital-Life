"""Add explicit fixed or geometry-derived muscle moment-arm mode."""

from alembic import op
import sqlalchemy as sa

revision = "0030_muscle_moment_arm_mode"
down_revision = "0029_muscle_force_factors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.add_column(
            sa.Column("moment_arm_mode", sa.String(length=16), nullable=False, server_default="fixed"),
        )
        batch.create_check_constraint(
            "ck_muscle_moment_arm_mode",
            "moment_arm_mode IN ('fixed', 'geometric')",
        )
        batch.alter_column("moment_arm_mode", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.drop_constraint("ck_muscle_moment_arm_mode", type_="check")
        batch.drop_column("moment_arm_mode")
