"""Persist owner-scoped MHR action registries."""

from alembic import op
import sqlalchemy as sa

revision = "0028_mhr_action_registries"
down_revision = "0027_plan_step_result_detail"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mhr_action_registries",
        sa.Column("registry_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_family", sa.String(length=256), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "model_family", name="uq_mhr_registry_entity_model"),
        sa.CheckConstraint("revision >= 1", name="ck_mhr_registry_revision"),
    )
    op.create_index("ix_mhr_registries_entity_updated", "mhr_action_registries", ["entity_id", "updated_at"])


def downgrade() -> None:
    op.drop_index("ix_mhr_registries_entity_updated", table_name="mhr_action_registries")
    op.drop_table("mhr_action_registries")
