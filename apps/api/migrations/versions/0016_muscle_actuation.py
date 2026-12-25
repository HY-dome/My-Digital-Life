"""Add bounded muscle actuator profiles and activation history."""

from alembic import op
import sqlalchemy as sa

revision = "0016_muscle_actuation"
down_revision = "0015_articulated_body"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "muscle_profiles",
        sa.Column("muscle_id", sa.String(length=36), primary_key=True),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("origin_joint", sa.String(length=120), nullable=False),
        sa.Column("insertion_joint", sa.String(length=120), nullable=False),
        sa.Column("target_joint", sa.String(length=120), nullable=False),
        sa.Column("torque_axis_xyz", sa.JSON(), nullable=False),
        sa.Column("origin_offset_m", sa.JSON(), nullable=False),
        sa.Column("insertion_offset_m", sa.JSON(), nullable=False),
        sa.Column("max_isometric_force_n", sa.Float(), nullable=False),
        sa.Column("optimal_fiber_length_m", sa.Float(), nullable=False),
        sa.Column("tendon_slack_length_m", sa.Float(), nullable=False),
        sa.Column("pennation_angle_rad", sa.Float(), nullable=False),
        sa.Column("moment_arm_m", sa.Float(), nullable=False),
        sa.Column("activation_tau_s", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rig_id", "name", name="uq_muscle_profile_rig_name"),
        sa.CheckConstraint("max_isometric_force_n > 0 AND max_isometric_force_n <= 10000", name="ck_muscle_force"),
        sa.CheckConstraint("optimal_fiber_length_m > 0 AND optimal_fiber_length_m <= 1", name="ck_muscle_fiber_length"),
        sa.CheckConstraint("tendon_slack_length_m >= 0 AND tendon_slack_length_m <= 2", name="ck_muscle_tendon_length"),
        sa.CheckConstraint("pennation_angle_rad >= 0 AND pennation_angle_rad < 1.5", name="ck_muscle_pennation"),
        sa.CheckConstraint("moment_arm_m >= 0.001 AND moment_arm_m <= 0.2", name="ck_muscle_moment_arm"),
    )
    op.create_index("ix_muscle_profiles_entity_rig", "muscle_profiles", ["entity_id", "rig_id"])

    op.create_table(
        "muscle_activation_frames",
        sa.Column("frame_id", sa.String(length=36), primary_key=True),
        sa.Column("muscle_id", sa.String(length=36), sa.ForeignKey("muscle_profiles.muscle_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("excitation", sa.Float(), nullable=False),
        sa.Column("activation", sa.Float(), nullable=False),
        sa.Column("musculotendon_length_m", sa.Float(), nullable=False),
        sa.Column("normalized_fiber_length", sa.Float(), nullable=False),
        sa.Column("force_n", sa.Float(), nullable=False),
        sa.Column("torque_nm", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("muscle_id", "revision", name="uq_muscle_frame_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_muscle_frame_revision"),
        sa.CheckConstraint("activation >= 0 AND activation <= 1", name="ck_muscle_frame_activation"),
        sa.CheckConstraint("excitation >= 0 AND excitation <= 1", name="ck_muscle_frame_excitation"),
    )
    op.create_index("ix_muscle_frames_entity_created", "muscle_activation_frames", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_muscle_frames_entity_created", table_name="muscle_activation_frames")
    op.drop_table("muscle_activation_frames")
    op.drop_index("ix_muscle_profiles_entity_rig", table_name="muscle_profiles")
    op.drop_table("muscle_profiles")
