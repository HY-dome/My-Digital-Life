"""Add user accounts and life entity ownership."""
from alembic import op
import sqlalchemy as sa
revision = "0007_user_ownership"
down_revision = "0006_agent_review"
branch_labels = None
depends_on = None
def upgrade():
    op.create_table("users",
        sa.Column("user_id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("username"))
    op.create_index("ix_users_username", "users", ["username"], unique=True)
    op.add_column("lives", sa.Column("owner_user_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_lives_owner_user_id_users", "lives", "users", ["owner_user_id"], ["user_id"], ondelete="SET NULL")
    op.create_index("ix_lives_owner_user_id", "lives", ["owner_user_id"])
def downgrade():
    op.drop_index("ix_lives_owner_user_id", table_name="lives")
    op.drop_constraint("fk_lives_owner_user_id_users", "lives", type_="foreignkey")
    op.drop_column("lives", "owner_user_id")
    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")
