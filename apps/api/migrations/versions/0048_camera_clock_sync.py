"""Add NTP-style camera clock synchronization measurements."""
from alembic import op
import sqlalchemy as sa

revision = "0048_camera_clock_sync"
down_revision = "0047_camera_source_heartbeats"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("camera_source_heartbeats", sa.Column("pending_sync_id", sa.String(36), nullable=True))
    op.add_column("camera_source_heartbeats", sa.Column("pending_server_received_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("camera_source_heartbeats", sa.Column("pending_server_sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("camera_source_heartbeats", sa.Column("last_sync_id", sa.String(36), nullable=True))
    op.add_column("camera_source_heartbeats", sa.Column("clock_offset_ms", sa.Float(), nullable=True))
    op.add_column("camera_source_heartbeats", sa.Column("clock_round_trip_ms", sa.Float(), nullable=True))
    op.add_column("camera_source_heartbeats", sa.Column("clock_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_camera_source_heartbeats_pending_sync",
        "camera_source_heartbeats",
        ["simulation_id", "pending_sync_id"],
    )


def downgrade():
    op.drop_index("ix_camera_source_heartbeats_pending_sync", table_name="camera_source_heartbeats")
    op.drop_column("camera_source_heartbeats", "clock_synced_at")
    op.drop_column("camera_source_heartbeats", "clock_round_trip_ms")
    op.drop_column("camera_source_heartbeats", "clock_offset_ms")
    op.drop_column("camera_source_heartbeats", "last_sync_id")
    op.drop_column("camera_source_heartbeats", "pending_server_sent_at")
    op.drop_column("camera_source_heartbeats", "pending_server_received_at")
    op.drop_column("camera_source_heartbeats", "pending_sync_id")
