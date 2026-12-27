"""Record measured balance outcomes after sandbox correction execution."""

from alembic import op
import sqlalchemy as sa

revision = "0021_balance_outcome"
down_revision = "0020_balance_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("balance_control_proposals", sa.Column("post_balance_revision", sa.Integer(), nullable=True))
    op.add_column("balance_control_proposals", sa.Column("stability_margin_after_m", sa.Float(), nullable=True))
    op.add_column("balance_control_proposals", sa.Column("balance_improved", sa.Boolean(), nullable=True))
    op.add_column("balance_control_proposals", sa.Column("evaluation_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("balance_control_proposals", "evaluation_note")
    op.drop_column("balance_control_proposals", "balance_improved")
    op.drop_column("balance_control_proposals", "stability_margin_after_m")
    op.drop_column("balance_control_proposals", "post_balance_revision")
