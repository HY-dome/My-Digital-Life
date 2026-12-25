"""Persist muscle fiber velocity and force multipliers."""

from alembic import op
import sqlalchemy as sa

revision = "0029_muscle_force_factors"
down_revision = "0028_mhr_action_registries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "muscle_activation_frames",
        sa.Column("fiber_velocity_m_s", sa.Float(), nullable=False, server_default=sa.text("0.0")),
    )
    op.add_column(
        "muscle_activation_frames",
        sa.Column("force_length_factor", sa.Float(), nullable=False, server_default=sa.text("1.0")),
    )
    op.add_column(
        "muscle_activation_frames",
        sa.Column("force_velocity_factor", sa.Float(), nullable=False, server_default=sa.text("1.0")),
    )
    op.alter_column("muscle_activation_frames", "fiber_velocity_m_s", server_default=None)
    op.alter_column("muscle_activation_frames", "force_length_factor", server_default=None)
    op.alter_column("muscle_activation_frames", "force_velocity_factor", server_default=None)


def downgrade() -> None:
    op.drop_column("muscle_activation_frames", "force_velocity_factor")
    op.drop_column("muscle_activation_frames", "force_length_factor")
    op.drop_column("muscle_activation_frames", "fiber_velocity_m_s")
