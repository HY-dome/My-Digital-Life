"""Add motivational drive state and event history."""

from alembic import op
import sqlalchemy as sa

revision = "0004_drive_state"
down_revision = "0003_goals_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drive_states",
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("energy_need", sa.Float(), nullable=False, server_default="0.2"),
        sa.Column("social_need", sa.Float(), nullable=False, server_default="0.2"),
        sa.Column("safety_need", sa.Float(), nullable=False, server_default="0.1"),
        sa.Column("comfort_need", sa.Float(), nullable=False, server_default="0.15"),
        sa.Column("curiosity_drive", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("competence_drive", sa.Float(), nullable=False, server_default="0.4"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("energy_need >= 0 AND energy_need <= 1", name="ck_drive_energy_need"),
        sa.CheckConstraint("social_need >= 0 AND social_need <= 1", name="ck_drive_social_need"),
        sa.CheckConstraint("safety_need >= 0 AND safety_need <= 1", name="ck_drive_safety_need"),
        sa.CheckConstraint("comfort_need >= 0 AND comfort_need <= 1", name="ck_drive_comfort_need"),
        sa.CheckConstraint("curiosity_drive >= 0 AND curiosity_drive <= 1", name="ck_drive_curiosity"),
        sa.CheckConstraint("competence_drive >= 0 AND competence_drive <= 1", name="ck_drive_competence"),
    )
    op.create_table(
        "drive_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="user"),
        sa.Column("changes", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "revision", name="uq_drive_event_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_drive_event_revision"),
    )
    op.create_index("ix_drive_events_entity_id", "drive_events", ["entity_id"])


def downgrade() -> None:
    op.drop_index("ix_drive_events_entity_id", table_name="drive_events")
    op.drop_table("drive_events")
    op.drop_table("drive_states")
