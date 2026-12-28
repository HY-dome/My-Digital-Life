"""Persist append-only owner screening reviews for muscle parameters."""
from alembic import op
import sqlalchemy as sa

revision = "0038_muscle_parameter_review_events"
down_revision = "0037_muscle_parameter_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "muscle_parameter_review_events",
        sa.Column("review_id", sa.String(length=36), primary_key=True),
        sa.Column("muscle_id", sa.String(length=36), sa.ForeignKey("muscle_profiles.muscle_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("idempotency_key", sa.String(length=96), nullable=False),
        sa.Column("evidence_sha256", sa.String(length=64), nullable=False),
        sa.Column("parameter_snapshot", sa.JSON(), nullable=False),
        sa.Column("decision", sa.String(length=40), nullable=False),
        sa.Column("review_scope", sa.String(length=32), nullable=False, server_default="owner_screening_only"),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('accept_for_external_validation', 'reject')", name="ck_muscle_review_decision"),
        sa.CheckConstraint("review_scope = 'owner_screening_only'", name="ck_muscle_review_scope"),
        sa.UniqueConstraint("muscle_id", "idempotency_key", name="uq_muscle_review_idempotency"),
    )
    op.create_index("ix_muscle_reviews_entity_created", "muscle_parameter_review_events", ["entity_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_muscle_reviews_entity_created", table_name="muscle_parameter_review_events")
    op.drop_table("muscle_parameter_review_events")
