"""Add human-reviewed balance correction proposal audit records."""

from alembic import op
import sqlalchemy as sa

revision = "0020_balance_control"
down_revision = "0019_body_balance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "balance_control_proposals",
        sa.Column("proposal_id", sa.String(length=36), primary_key=True),
        sa.Column("profile_id", sa.String(length=36), sa.ForeignKey("body_balance_profiles.profile_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("source_balance_revision", sa.Integer(), nullable=False),
        sa.Column("source_pose_revision", sa.Integer(), nullable=False),
        sa.Column("control_joint_name", sa.String(length=120), nullable=False),
        sa.Column("requested_rotation_xyzw", sa.JSON(), nullable=False),
        sa.Column("correction_rad_xyz", sa.JSON(), nullable=False),
        sa.Column("stability_margin_before_m", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reviewed_by", sa.String(length=128), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_pose_revision", sa.Integer(), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "revision", name="uq_balance_control_proposal_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_balance_control_proposal_revision"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'executed')", name="ck_balance_control_proposal_status"),
    )
    op.create_index("ix_balance_control_proposals_entity_status", "balance_control_proposals", ["entity_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_balance_control_proposals_entity_status", table_name="balance_control_proposals")
    op.drop_table("balance_control_proposals")
