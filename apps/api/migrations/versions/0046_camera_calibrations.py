"""Persist camera intrinsics, distortion and camera-to-world calibration."""
from alembic import op
import sqlalchemy as sa
revision="0046_camera_calibrations"
down_revision="0045_world_object_tracks"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table(
        "camera_calibrations",
        sa.Column("camera_id",sa.String(36),primary_key=True),
        sa.Column("simulation_id",sa.String(36),sa.ForeignKey("simulation_sessions.simulation_id",ondelete="CASCADE"),nullable=False),
        sa.Column("entity_id",sa.String(36),sa.ForeignKey("lives.entity_id",ondelete="CASCADE"),nullable=False),
        sa.Column("source_id",sa.String(128),nullable=False),
        sa.Column("revision",sa.Integer(),nullable=False),
        sa.Column("image_width",sa.Integer(),nullable=False),
        sa.Column("image_height",sa.Integer(),nullable=False),
        sa.Column("intrinsics",sa.JSON(),nullable=False),
        sa.Column("camera_to_world",sa.JSON(),nullable=False),
        sa.Column("distortion_model",sa.String(24),nullable=False,server_default="none"),
        sa.Column("distortion_coefficients",sa.JSON(),nullable=False),
        sa.Column("calibration_status",sa.String(40),nullable=False,server_default="geometry_validated_unverified"),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("updated_at",sa.DateTime(timezone=True),nullable=False),
        sa.UniqueConstraint("simulation_id","source_id",name="uq_camera_calibration_source"),
        sa.CheckConstraint("revision >= 1",name="ck_camera_calibration_revision_positive"),
        sa.CheckConstraint("image_width >= 1 AND image_height >= 1",name="ck_camera_calibration_image_size_positive"),
        sa.CheckConstraint("distortion_model IN ('none', 'brown_conrady')",name="ck_camera_calibration_distortion_model"),
        sa.CheckConstraint("calibration_status = 'geometry_validated_unverified'",name="ck_camera_calibration_status"),
    )
    op.create_index("ix_camera_calibrations_entity_simulation","camera_calibrations",["entity_id","simulation_id"])

def downgrade():
    op.drop_index("ix_camera_calibrations_entity_simulation",table_name="camera_calibrations")
    op.drop_table("camera_calibrations")
