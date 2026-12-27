"""Add rigid-body translation state and persisted root position to body poses."""

from alembic import op
import sqlalchemy as sa

revision = "0018_rigid_body_motion"
down_revision = "0017_joint_dynamics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("body_poses", sa.Column("root_position_m", sa.JSON(), nullable=True))
    op.create_table(
        "rigid_body_profiles",
        sa.Column("profile_id", sa.String(length=36), primary_key=True),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("mass_kg", sa.Float(), nullable=False),
        sa.Column("collision_radius_m", sa.Float(), nullable=False),
        sa.Column("restitution", sa.Float(), nullable=False),
        sa.Column("friction", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rig_id", name="uq_rigid_body_profile_rig"),
        sa.CheckConstraint("mass_kg > 0 AND mass_kg <= 10000", name="ck_rigid_body_mass"),
        sa.CheckConstraint("collision_radius_m > 0 AND collision_radius_m <= 10", name="ck_rigid_body_radius"),
        sa.CheckConstraint("restitution >= 0 AND restitution <= 1", name="ck_rigid_body_restitution"),
        sa.CheckConstraint("friction >= 0 AND friction <= 2", name="ck_rigid_body_friction"),
    )
    op.create_index("ix_rigid_body_profiles_entity_sim", "rigid_body_profiles", ["entity_id", "simulation_id"])
    op.create_table(
        "rigid_body_frames",
        sa.Column("frame_id", sa.String(length=36), primary_key=True),
        sa.Column("profile_id", sa.String(length=36), sa.ForeignKey("rigid_body_profiles.profile_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("position_xyz_m", sa.JSON(), nullable=False),
        sa.Column("velocity_xyz_m_s", sa.JSON(), nullable=False),
        sa.Column("acceleration_xyz_m_s2", sa.JSON(), nullable=False),
        sa.Column("contact_ground", sa.Boolean(), nullable=False),
        sa.Column("normal_impulse_ns", sa.Float(), nullable=False),
        sa.Column("friction_impulse_ns", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "revision", name="uq_rigid_body_frame_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_rigid_body_frame_revision"),
    )
    op.create_index("ix_rigid_body_frames_entity_created", "rigid_body_frames", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_rigid_body_frames_entity_created", table_name="rigid_body_frames")
    op.drop_table("rigid_body_frames")
    op.drop_index("ix_rigid_body_profiles_entity_sim", table_name="rigid_body_profiles")
    op.drop_table("rigid_body_profiles")
    op.drop_column("body_poses", "root_position_m")
