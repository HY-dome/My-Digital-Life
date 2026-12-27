"""Add deterministic simulation tick history."""

from alembic import op
import sqlalchemy as sa

revision = "0014_simulation_ticks"
down_revision = "0013_simulation_world"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "simulation_ticks",
        sa.Column("tick_id", sa.String(length=36), primary_key=True),
        sa.Column("simulation_id", sa.String(length=36), sa.ForeignKey("simulation_sessions.simulation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("tick_index", sa.Integer(), nullable=False),
        sa.Column("delta_seconds", sa.Float(), nullable=False),
        sa.Column("object_updates", sa.JSON(), nullable=False),
        sa.Column("collisions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("simulation_id", "tick_index", name="uq_simulation_tick_index"),
        sa.CheckConstraint("tick_index >= 1", name="ck_simulation_tick_index"),
        sa.CheckConstraint("delta_seconds > 0 AND delta_seconds <= 1", name="ck_simulation_tick_delta"),
    )
    op.create_index("ix_simulation_ticks_simulation_created", "simulation_ticks", ["simulation_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_simulation_ticks_simulation_created", table_name="simulation_ticks")
    op.drop_table("simulation_ticks")
