"""Widen Alembic's version column before long revision identifiers."""

from alembic import op
import sqlalchemy as sa

revision = "0031_version_table_widen"
down_revision = "0031_muscle_path_guide_points"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Alembic creates version_num as VARCHAR(32). Later revision identifiers
    # exceed that size; widen it before those migrations are recorded.
    with op.batch_alter_table("alembic_version") as batch_op:
        batch_op.alter_column(
            "version_num",
            existing_type=sa.String(length=32),
            type_=sa.String(length=64),
            existing_nullable=False,
        )


def downgrade() -> None:
    # Keep the wider column: later applied revision identifiers may need it.
    pass
