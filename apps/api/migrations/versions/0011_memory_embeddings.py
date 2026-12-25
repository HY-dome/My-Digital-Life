"""Add portable memory embedding storage."""

from alembic import op
import sqlalchemy as sa

revision = "0011_memory_embeddings"
down_revision = "0010_memory_candidate_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_embeddings",
        sa.Column("embedding_id", sa.String(length=36), primary_key=True),
        sa.Column("memory_id", sa.String(length=36), sa.ForeignKey("memory_records.memory_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(length=128), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("vector", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("memory_id", "provider", "model", name="uq_memory_embedding_provider_model"),
        sa.CheckConstraint("dimensions > 0 AND dimensions <= 4096", name="ck_memory_embedding_dimensions"),
    )
    op.create_index("ix_memory_embeddings_entity_provider_model", "memory_embeddings", ["entity_id", "provider", "model"])


def downgrade() -> None:
    op.drop_index("ix_memory_embeddings_entity_provider_model", table_name="memory_embeddings")
    op.drop_table("memory_embeddings")
