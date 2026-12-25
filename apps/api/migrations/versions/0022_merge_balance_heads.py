"""Merge the two balance-control migration heads."""

revision = "0022_merge_balance_heads"
down_revision = ("0021_balance_execution", "0021_balance_outcome")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
