"""Record explicit execution of approved balance corrections."""

from alembic import op
import sqlalchemy as sa

revision = "0021_balance_execution"
down_revision = "0020_balance_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("balance_control_proposals") as batch:
        batch.drop_constraint("ck_balance_control_proposal_status", type_="check")
        batch.create_check_constraint(
            "ck_balance_control_proposal_status",
            "status IN ('pending', 'approved', 'rejected', 'executed')",
        )
        batch.add_column(sa.Column("executed_pose_revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("balance_control_proposals") as batch:
        batch.drop_column("executed_at")
        batch.drop_column("executed_pose_revision")
        batch.drop_constraint("ck_balance_control_proposal_status", type_="check")
        batch.create_check_constraint(
            "ck_balance_control_proposal_status",
            "status IN ('pending', 'approved', 'rejected')",
        )
