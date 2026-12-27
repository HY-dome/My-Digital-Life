"""Add persistent simulation sessions, world objects, observations and events."""

from alembic import op
import sqlalchemy as sa

revision = "0013_simulation_world"
down_revision = "0012_experience_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "simulation_sessions",
        sa.Column("simulation_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("scene_name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="created"),
        sa.Column("seed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("world_state", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('created', 'running', 'paused', 'completed', 'aborted')", name="ck_simulation_session_status"),
    )
    op.create_index("ix_simulation_sessions_entity_created", "simulation_sessions", ["entity_id", "created_at"])

    op.create_table(
        "world_objects",
        sa.Column("object_id", sa.String(length=36), primary_key=True),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("properties", sa.JSON(), nullable=False),
        sa.Column("position", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('agent', 'prop', 'hazard', 'location', 'resource')", name="ck_world_object_kind"),
    )
    op.create_index("ix_world_objects_simulation_kind", "world_objects", ["simulation_id", "kind"])

    op.create_table(
        "world_observations",
        sa.Column("observation_id", sa.String(length=36), primary_key=True),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_object_id", sa.String(length=36), sa.ForeignKey("world_objects.object_id", ondelete="SET NULL"), nullable=True),
        sa.Column("observation_type", sa.String(length=24), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("observation_type IN ('visual', 'proximity', 'collision', 'state_change', 'interaction', 'system')", name="ck_world_observation_type"),
    )
    op.create_index("ix_world_observations_simulation_created", "world_observations", ["simulation_id", "created_at"])
    op.create_index("ix_world_observations_entity_type", "world_observations", ["entity_id", "observation_type"])

    op.create_table(
        "simulation_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("observation_ids", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="recorded"),
        sa.Column("feedback_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("simulation_id", "external_event_id", name="uq_simulation_event_external_id"),
        sa.CheckConstraint("event_type IN ('rest_completed', 'social_interaction_positive', 'social_interaction_negative', 'hazard_detected', 'hazard_resolved', 'exploration_completed', 'learning_completed', 'task_failed', 'goal_step_completed')", name="ck_simulation_event_type"),
        sa.CheckConstraint("status IN ('recorded', 'processed', 'rejected')", name="ck_simulation_event_status"),
    )
    op.create_index("ix_simulation_events_entity_created", "simulation_events", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_simulation_events_entity_created", table_name="simulation_events")
    op.drop_table("simulation_events")
    op.drop_index("ix_world_observations_entity_type", table_name="world_observations")
    op.drop_index("ix_world_observations_simulation_created", table_name="world_observations")
    op.drop_table("world_observations")
    op.drop_index("ix_world_objects_simulation_kind", table_name="world_objects")
    op.drop_table("world_objects")
    op.drop_index("ix_simulation_sessions_entity_created", table_name="simulation_sessions")
    op.drop_table("simulation_sessions")
