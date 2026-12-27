"""Add deterministic simulation experience feedback audit."""

from alembic import op
import sqlalchemy as sa

revision = "0012_experience_feedback"
down_revision = "0011_memory_embeddings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experience_feedback_events",
        sa.Column("feedback_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="simulation"),
        sa.Column("goal_id", sa.String(length=36), sa.ForeignKey("goals.goal_id", ondelete="SET NULL"), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("drive_before", sa.JSON(), nullable=False),
        sa.Column("drive_after", sa.JSON(), nullable=False),
        sa.Column("goal_progress_before", sa.Float(), nullable=True),
        sa.Column("goal_progress_after", sa.Float(), nullable=True),
        sa.Column("goal_progress_delta", sa.Float(), nullable=True),
        sa.Column("rules_applied", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "external_event_id", name="uq_experience_feedback_external_event"),
        sa.CheckConstraint("source = 'simulation'", name="ck_experience_feedback_source"),
        sa.CheckConstraint("event_type IN ('rest_completed', 'social_interaction_positive', 'social_interaction_negative', 'hazard_detected', 'hazard_resolved', 'exploration_completed', 'learning_completed', 'task_failed', 'goal_step_completed')", name="ck_experience_feedback_event_type"),
    )
    op.create_index(
        "ix_experience_feedback_entity_created",
        "experience_feedback_events",
        ["entity_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_experience_feedback_entity_created", table_name="experience_feedback_events")
    op.drop_table("experience_feedback_events")
