"""Make simulation observations idempotent by external source identity."""

from alembic import op
import sqlalchemy as sa

revision = "0044_world_observation_idempotency"
down_revision = "0043_world_object_observation_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("world_observations") as batch_op:
        batch_op.add_column(sa.Column("external_observation_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("request_sha256", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("world_update_result", sa.JSON(), nullable=True))
        batch_op.create_unique_constraint(
            "uq_world_observation_external_id",
            ["simulation_id", "external_observation_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("world_observations") as batch_op:
        batch_op.drop_constraint("uq_world_observation_external_id", type_="unique")
        batch_op.drop_column("world_update_result")
        batch_op.drop_column("request_sha256")
        batch_op.drop_column("external_observation_id")
