"""Persist the client-reported outcome detail for each plan step."""

from alembic import op
import sqlalchemy as sa

revision = "0027_plan_step_result_detail"
down_revision = "0026_cancelled_plan_steps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plan_steps", sa.Column("result_detail", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("plan_steps", "result_detail")
