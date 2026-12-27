"""Add per-joint sandbox dynamics profiles and state history."""

from alembic import op
import sqlalchemy as sa

revision = "0017_joint_dynamics"
down_revision = "0016_muscle_actuation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "joint_dynamics_profiles",
        sa.Column("profile_id", sa.String(length=36), primary_key=True),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("joint_name", sa.String(length=120), nullable=False),
        sa.Column("inertia_kg_m2", sa.JSON(), nullable=False),
        sa.Column("damping_nm_s_rad", sa.JSON(), nullable=False),
        sa.Column("max_torque_nm", sa.JSON(), nullable=False),
        sa.Column("max_speed_rad_s", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rig_id", "joint_name", name="uq_joint_dynamics_rig_joint"),
    )
    op.create_index("ix_joint_dynamics_profiles_entity_rig", "joint_dynamics_profiles", ["entity_id", "rig_id"])

    op.create_table(
        "joint_dynamics_frames",
        sa.Column("frame_id", sa.String(length=36), primary_key=True),
        sa.Column("profile_id", sa.String(length=36), sa.ForeignKey("joint_dynamics_profiles.profile_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("applied_torque_nm", sa.JSON(), nullable=False),
        sa.Column("angle_xyz_rad", sa.JSON(), nullable=False),
        sa.Column("angular_velocity_xyz_rad_s", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "revision", name="uq_joint_dynamics_frame_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_joint_dynamics_frame_revision"),
    )
    op.create_index("ix_joint_dynamics_frames_entity_created", "joint_dynamics_frames", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_joint_dynamics_frames_entity_created", table_name="joint_dynamics_frames")
    op.drop_table("joint_dynamics_frames")
    op.drop_index("ix_joint_dynamics_profiles_entity_rig", table_name="joint_dynamics_profiles")
    op.drop_table("joint_dynamics_profiles")
