"""为肌肉参数验证独立审核与撤销建立只追加审计事件。"""
from alembic import op
import sqlalchemy as sa

revision = "0063_muscle_validation_review_audit"
down_revision = "0062_muscle_validation_code_evidence_roles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_parameter_validation_audit_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("validation_id", sa.String(36), sa.ForeignKey("muscle_parameter_validations.validation_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(16), nullable=False),
        sa.Column("from_status", sa.String(24), nullable=False),
        sa.Column("to_status", sa.String(24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_manifest_sha256", sa.String(64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("event_type IN ('decision', 'revoked')", name="ck_muscle_validation_audit_event_type"),
        sa.CheckConstraint("length(evidence_manifest_sha256) = 64", name="ck_muscle_validation_audit_evidence_sha256"),
    )
    op.create_index(
        "ix_muscle_validation_audit_validation_created",
        "muscle_parameter_validation_audit_events",
        ["validation_id", "created_at"],
    )

    if op.get_bind().dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_audit_no_update
            BEFORE UPDATE ON muscle_parameter_validation_audit_events
            BEGIN SELECT RAISE(ABORT, 'Muscle validation audit events are append-only'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_audit_no_delete
            BEFORE DELETE ON muscle_parameter_validation_audit_events
            BEGIN SELECT RAISE(ABORT, 'Muscle validation audit events cannot be deleted'); END
        """)
    elif op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_validation_audit_mutation()
            RETURNS trigger AS $mva$
            BEGIN RAISE EXCEPTION 'Muscle validation audit events are append-only'; END;
            $mva$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_audit_immutable
            BEFORE UPDATE OR DELETE ON muscle_parameter_validation_audit_events
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_validation_audit_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_validation_audit_no_update")
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_validation_audit_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_validation_audit_immutable ON muscle_parameter_validation_audit_events")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_validation_audit_mutation()")
    op.drop_index(
        "ix_muscle_validation_audit_validation_created",
        table_name="muscle_parameter_validation_audit_events",
    )
    op.drop_table("muscle_parameter_validation_audit_events")
