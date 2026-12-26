"""Persist execution outcomes for reviewed agent proposals."""

from alembic import op
import sqlalchemy as sa

revision = "0036_agent_proposal_execution_outcomes"
down_revision = "0035_body_action_resume"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep SQLite and PostgreSQL schema evolution consistent.
    with op.batch_alter_table("agent_proposals") as batch_op:
        batch_op.add_column(sa.Column("executed_pose_revision", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("post_balance_revision", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("stability_margin_after_m", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("balance_improved", sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column("evaluation_note", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_proposals") as batch_op:
        batch_op.drop_column("evaluation_note")
        batch_op.drop_column("balance_improved")
        batch_op.drop_column("stability_margin_after_m")
        batch_op.drop_column("post_balance_revision")
        batch_op.drop_column("executed_at")
        batch_op.drop_column("executed_pose_revision")
