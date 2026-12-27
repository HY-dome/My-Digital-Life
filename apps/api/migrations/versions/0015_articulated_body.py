"""Add articulated body rig definitions and deterministic pose history."""

from alembic import op
import sqlalchemy as sa

revision = "0015_articulated_body"
down_revision = "0014_simulation_ticks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "body_rigs",
        sa.Column("rig_id", sa.String(length=36), primary_key=True),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_id", sa.String(length=36), sa.ForeignKey("world_objects.object_id", ondelete="CASCADE"), nullable=False),
        sa.Column("rig_format", sa.String(length=32), nullable=False),
        sa.Column("joint_count", sa.Integer(), nullable=False),
        sa.Column("hierarchy", sa.JSON(), nullable=False),
        sa.Column("rest_pose", sa.JSON(), nullable=False),
        sa.Column("joint_limits", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("simulation_id", "object_id", name="uq_body_rig_simulation_object"),
        sa.CheckConstraint("joint_count >= 1 AND joint_count <= 512", name="ck_body_rig_joint_count"),
    )
    op.create_index("ix_body_rigs_entity_created", "body_rigs", ["entity_id", "created_at"])

    op.create_table(
        "body_poses",
        sa.Column("pose_id", sa.String(length=36), primary_key=True),
        sa.Column("rig_id", sa.String(length=36), sa.ForeignKey("body_rigs.rig_id", ondelete="CASCADE"), nullable=False),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("requested_rotations", sa.JSON(), nullable=False),
        sa.Column("applied_local_transforms", sa.JSON(), nullable=False),
        sa.Column("global_transforms", sa.JSON(), nullable=False),
        sa.Column("limit_hits", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rig_id", "revision", name="uq_body_pose_rig_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_body_pose_revision"),
    )
    op.create_index("ix_body_poses_entity_created", "body_poses", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_body_poses_entity_created", table_name="body_poses")
    op.drop_table("body_poses")
    op.drop_index("ix_body_rigs_entity_created", table_name="body_rigs")
    op.drop_table("body_rigs")
