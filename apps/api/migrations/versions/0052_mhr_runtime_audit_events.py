"""Add append-only MHR Runtime lifecycle audit events."""

from alembic import op
import sqlalchemy as sa

revision = "0052_mhr_runtime_audit_events"
down_revision = "0051_mhr_runtime_credentials"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mhr_runtime_audit_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "runtime_id",
            sa.String(length=128),
            sa.ForeignKey("mhr_runtime_principals.runtime_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("key_id", sa.String(length=128), nullable=True),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "actor_type IN ('admin_operator', 'system_provisioner')",
            name="ck_mhr_runtime_audit_actor_type",
        ),
        sa.CheckConstraint(
            "action IN ('principal_registered', 'principal_revoked', 'key_registered', 'key_revoked')",
            name="ck_mhr_runtime_audit_action",
        ),
    )
    op.create_index(
        "ix_mhr_runtime_audit_runtime_created",
        "mhr_runtime_audit_events",
        ["runtime_id", "created_at"],
    )
    op.create_index(
        "ix_mhr_runtime_audit_actor_created",
        "mhr_runtime_audit_events",
        ["actor_type", "actor_id", "created_at"],
    )


def downgrade():
    op.drop_index("ix_mhr_runtime_audit_actor_created", table_name="mhr_runtime_audit_events")
    op.drop_index("ix_mhr_runtime_audit_runtime_created", table_name="mhr_runtime_audit_events")
    op.drop_table("mhr_runtime_audit_events")
