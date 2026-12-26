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
    # SQLite cannot execute ALTER COLUMN directly. Alembic batch mode recreates
    # the table on SQLite and emits native ALTER COLUMN statements elsewhere.
    with op.batch_alter_table("muscle_activation_frames") as batch_op:
        batch_op.alter_column(
            "fiber_velocity_m_s",
            existing_type=sa.Float(),
            existing_nullable=False,
            server_default=None,
        )
        batch_op.alter_column(
            "force_length_factor",
            existing_type=sa.Float(),
            existing_nullable=False,
            server_default=None,
        )
        batch_op.alter_column(
            "force_velocity_factor",
            existing_type=sa.Float(),
            existing_nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    op.drop_column("muscle_activation_frames", "force_velocity_factor")
    op.drop_column("muscle_activation_frames", "force_length_factor")
    op.drop_column("muscle_activation_frames", "fiber_velocity_m_s")
