"""Add a separate audit field for reviewer grant revocation reasons."""

from alembic import op
import sqlalchemy as sa

revision = "0050_mhr_reviewer_revocation_reason"
down_revision = "0049_mhr_mapping_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "mhr_reviewer_grants",
        sa.Column("revocation_reason", sa.Text(), nullable=True),
    )


def downgrade():
    op.drop_column("mhr_reviewer_grants", "revocation_reason")
