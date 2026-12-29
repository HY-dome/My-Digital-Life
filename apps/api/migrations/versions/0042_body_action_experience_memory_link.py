"""Link owner-approved body-action failure candidates to explicit memory promotion."""

from alembic import op
import sqlalchemy as sa

revision = "0042_body_action_experience_memory_link"
down_revision = "0041_body_action_experience_candidates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("body_action_experience_candidates") as batch_op:
        batch_op.add_column(
            sa.Column(
                "promoted_memory_id",
                sa.String(length=36),
                sa.ForeignKey("memory_records.memory_id", ondelete="SET NULL", name="fk_body_action_experience_candidate_promoted_memory"),
                nullable=True,
            )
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
        batch_op.drop_column("promoted_memory_id")
