"""Link approved cognition proposals to generated draft plans."""

from alembic import op
import sqlalchemy as sa

revision = "0023_plan_cognition_source"
down_revision = "0022_merge_balance_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("plans") as batch:
        batch.add_column(sa.Column("source_proposal_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_plans_source_proposal_id_agent_proposals",
            "agent_proposals",
            ["source_proposal_id"],
            ["proposal_id"],
            ondelete="SET NULL",
        )
        batch.create_unique_constraint("uq_plans_source_proposal_id", ["source_proposal_id"])


def downgrade() -> None:
    with op.batch_alter_table("plans") as batch:
        batch.drop_constraint("uq_plans_source_proposal_id", type_="unique")
        batch.drop_constraint("fk_plans_source_proposal_id_agent_proposals", type_="foreignkey")
        batch.drop_column("source_proposal_id")
