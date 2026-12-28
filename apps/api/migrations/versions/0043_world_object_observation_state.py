"""Track evidence-backed observation state on simulation world objects."""

from alembic import op
import sqlalchemy as sa

revision = "0043_world_object_observation_state"
down_revision = "0042_body_action_experience_memory_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("world_objects") as batch_op:
        batch_op.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
        batch_op.add_column(sa.Column("is_visible", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("last_observation_confidence", sa.Float(), nullable=True))
        batch_op.create_check_constraint("ck_world_object_revision_positive", "revision >= 1")
        batch_op.create_check_constraint(
            "ck_world_object_observation_confidence",
            "last_observation_confidence IS NULL OR (last_observation_confidence >= 0 AND last_observation_confidence <= 1)",
        )


def downgrade() -> None:
    with op.batch_alter_table("world_objects") as batch_op:
        batch_op.drop_constraint("ck_world_object_observation_confidence", type_="check")
        batch_op.drop_constraint("ck_world_object_revision_positive", type_="check")
        batch_op.drop_column("last_observation_confidence")
        batch_op.drop_column("last_observed_at")
        batch_op.drop_column("is_visible")
        batch_op.drop_column("revision")
