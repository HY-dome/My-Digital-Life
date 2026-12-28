"""Track camera source process heartbeats independently from object detections."""
from alembic import op
import sqlalchemy as sa

revision = "0047_camera_source_heartbeats"
down_revision = "0046_camera_calibrations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "camera_source_heartbeats",
        sa.Column("heartbeat_id", sa.String(36), primary_key=True),
        sa.Column("simulation_id", sa.String(36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(128), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("simulation_id", "source_id", name="uq_camera_source_heartbeat"),
    )
    op.create_index(
        "ix_camera_source_heartbeats_entity_simulation",
        "camera_source_heartbeats",
        ["entity_id", "simulation_id"],
    )


def downgrade():
    op.drop_index("ix_camera_source_heartbeats_entity_simulation", table_name="camera_source_heartbeats")
    op.drop_table("camera_source_heartbeats")
