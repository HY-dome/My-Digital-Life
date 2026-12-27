"""Add user accounts and life entity ownership."""

from alembic import op
import sqlalchemy as sa

revision = "0007_user_ownership"
down_revision = "0006_agent_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    # Default batch mode uses native ALTER on PostgreSQL and table recreation
    # only on SQLite, where ALTER TABLE cannot add a foreign-key constraint.
    with op.batch_alter_table("lives") as batch:
        batch.add_column(sa.Column("owner_user_id", sa.String(36), nullable=True))
        batch.create_foreign_key(
            "fk_lives_owner_user_id_users",
            "users",
            ["owner_user_id"],
            ["user_id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_lives_owner_user_id", ["owner_user_id"])


def downgrade() -> None:
    with op.batch_alter_table("lives") as batch:
        batch.drop_index("ix_lives_owner_user_id")
        batch.drop_constraint("fk_lives_owner_user_id_users", type_="foreignkey")
        batch.drop_column("owner_user_id")

    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")
