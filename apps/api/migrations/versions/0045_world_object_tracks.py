"""Persist stable source-scoped world-object track identity and lifecycle."""

from alembic import op
import sqlalchemy as sa

revision = "0045_world_object_tracks"
down_revision = "0044_world_observation_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "world_object_tracks",
        sa.Column("track_record_id", sa.String(length=36), primary_key=True),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_id", sa.String(length=36), sa.ForeignKey("world_objects.object_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("track_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("last_frame_sequence", sa.Integer(), nullable=False),
        sa.Column("last_event_sha256", sa.String(length=64), nullable=False),
        sa.Column("consecutive_misses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("simulation_id", "source_id", "track_id", name="uq_world_track_source_identity"),
        sa.CheckConstraint("status IN ('visible', 'occluded', 'lost')", name="ck_world_track_status"),
        sa.CheckConstraint("last_frame_sequence >= 1", name="ck_world_track_sequence_positive"),
        sa.CheckConstraint("consecutive_misses >= 0", name="ck_world_track_misses_nonnegative"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_world_track_confidence"),
    )
    op.create_index(
        "ix_world_object_tracks_simulation_status",
        "world_object_tracks",
        ["simulation_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_world_object_tracks_simulation_status", table_name="world_object_tracks")
    op.drop_table("world_object_tracks")
