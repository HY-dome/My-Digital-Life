"""Link reviewed failure candidates to explicit episodic long-term memory promotion."""
from alembic import op
import sqlalchemy as sa

revision = "0042_body_action_experience_memory_promotion"
down_revision = "0041_body_action_experience_candidates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("body_action_experience_candidates") as batch_op:
        batch_op.add_column(sa.Column("promoted_memory_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_body_action_experience_candidate_memory",
            "memory_records",
            ["promoted_memory_id"],
            ["memory_id"],
            ondelete="SET NULL",
        )
        batch_op.create_unique_constraint(
            "uq_body_action_experience_candidate_promoted_memory",
            ["promoted_memory_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("body_action_experience_candidates") as batch_op:
        batch_op.drop_constraint(
            "uq_body_action_experience_candidate_promoted_memory",
            type_="unique",
        )
        batch_op.drop_constraint(
            "fk_body_action_experience_candidate_memory",
            type_="foreignkey",
        )
        batch_op.drop_column("promoted_at")
        batch_op.drop_column("promoted_memory_id")
