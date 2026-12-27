"""Initial digital life persistence schema."""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lives",
        sa.Column("entity_id", sa.String(length=36), primary_key=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="IDLE"),
        sa.Column("autonomy_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_action", sa.String(length=32), nullable=False, server_default="IDLE"),
        sa.Column("execution_id", sa.String(length=128), nullable=True),
        sa.Column("execution_status", sa.String(length=16), nullable=False, server_default="idle"),
        sa.Column("execution_revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('IDLE', 'ACTING', 'PAUSED', 'STOPPED')", name="ck_life_status"),
        sa.CheckConstraint("execution_status IN ('idle', 'queued', 'running', 'paused', 'completed', 'failed', 'cancelled')", name="ck_life_execution_status"),
    )
    op.create_table(
        "execution_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("execution_id", sa.String(length=128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "execution_id", "revision", name="uq_execution_event_revision"),
        sa.CheckConstraint("status IN ('queued', 'running', 'paused', 'completed', 'failed', 'cancelled')", name="ck_execution_event_status"),
    )
    op.create_index("ix_execution_events_entity_id", "execution_events", ["entity_id"])
    op.create_index("ix_execution_events_execution_id", "execution_events", ["execution_id"])


def downgrade() -> None:
    op.drop_index("ix_execution_events_execution_id", table_name="execution_events")
    op.drop_index("ix_execution_events_entity_id", table_name="execution_events")
    op.drop_table("execution_events")
    op.drop_table("lives")
