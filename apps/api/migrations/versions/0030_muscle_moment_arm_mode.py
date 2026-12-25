"""Add explicit fixed or geometry-derived muscle moment-arm mode."""

from alembic import op
import sqlalchemy as sa

revision = "0030_muscle_moment_arm_mode"
down_revision = "0029_muscle_force_factors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "muscle_profiles",
        sa.Column("moment_arm_mode", sa.String(length=16), nullable=False, server_default="fixed"),
    )
    op.create_check_constraint(
        "ck_muscle_moment_arm_mode",
        "muscle_profiles",
        "moment_arm_mode IN ('fixed', 'geometric')",
    )
    op.alter_column("muscle_profiles", "moment_arm_mode", server_default=None)


def downgrade() -> None:
    op.drop_constraint("ck_muscle_moment_arm_mode", "muscle_profiles", type_="check")
    op.drop_column("muscle_profiles", "moment_arm_mode")
