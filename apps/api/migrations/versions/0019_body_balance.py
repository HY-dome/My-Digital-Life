"""Add explicit segment mass distribution and balance evaluation history."""

from alembic import op
import sqlalchemy as sa

revision = "0019_body_balance"
down_revision = "0018_rigid_body_motion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "body_balance_profiles",
        sa.Column("profile_id", sa.String(length=36), primary_key=True),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("segments", sa.JSON(), nullable=False),
        sa.Column("support_joint_names", sa.JSON(), nullable=False),
        sa.Column("contact_tolerance_m", sa.Float(), nullable=False),
        sa.Column("support_radius_m", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rig_id", name="uq_body_balance_profile_rig"),
        sa.CheckConstraint("contact_tolerance_m >= 0 AND contact_tolerance_m <= 0.5", name="ck_balance_contact_tolerance"),
        sa.CheckConstraint("support_radius_m > 0 AND support_radius_m <= 2", name="ck_balance_support_radius"),
    )
    op.create_index("ix_body_balance_profiles_entity_sim", "body_balance_profiles", ["entity_id", "simulation_id"])
    op.create_table(
        "body_balance_frames",
        sa.Column("frame_id", sa.String(length=36), primary_key=True),
        sa.Column("profile_id", sa.String(length=36), sa.ForeignKey("body_balance_profiles.profile_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("pose_revision", sa.Integer(), nullable=False),
        sa.Column("total_mass_kg", sa.Float(), nullable=False),
        sa.Column("center_of_mass_xyz_m", sa.JSON(), nullable=False),
        sa.Column("support_contacts", sa.JSON(), nullable=False),
        sa.Column("support_hull_xz_m", sa.JSON(), nullable=False),
        sa.Column("stability_margin_m", sa.Float(), nullable=False),
        sa.Column("stable", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "revision", name="uq_body_balance_frame_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_body_balance_frame_revision"),
    )
    op.create_index("ix_body_balance_frames_entity_created", "body_balance_frames", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_body_balance_frames_entity_created", table_name="body_balance_frames")
    op.drop_table("body_balance_frames")
    op.drop_index("ix_body_balance_profiles_entity_sim", table_name="body_balance_profiles")
    op.drop_table("body_balance_profiles")
