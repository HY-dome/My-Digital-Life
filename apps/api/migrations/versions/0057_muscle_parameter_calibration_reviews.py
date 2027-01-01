"""Add independent source-review records for muscle parameters."""
from alembic import op
import sqlalchemy as sa

revision = "0057_muscle_parameter_calibration_reviews"
down_revision = "0056_mhr_rig_review_binding"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_parameter_calibration_reviews",
        sa.Column("calibration_id", sa.String(length=36), primary_key=True),
        sa.Column("muscle_id", sa.String(length=36), sa.ForeignKey("muscle_profiles.muscle_id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("idempotency_key", sa.String(length=96), nullable=False),
        sa.Column("parameter_snapshot", sa.JSON(), nullable=False),
        sa.Column("parameter_snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("evidence_manifest", sa.JSON(), nullable=False),
        sa.Column("evidence_sha256", sa.String(length=64), nullable=False),
        sa.Column("reviewer_attestation", sa.Text(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("validation_level", sa.String(length=32), nullable=False, server_default="source_review_only"),
        sa.Column("review_scope", sa.String(length=40), nullable=False, server_default="independent_source_review_only"),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.UniqueConstraint("muscle_id", "idempotency_key", name="uq_muscle_calibration_idempotency"),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_muscle_calibration_decision"),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_muscle_calibration_status"),
        sa.CheckConstraint("validation_level = 'source_review_only'", name="ck_muscle_calibration_validation_level"),
        sa.CheckConstraint("review_scope = 'independent_source_review_only'", name="ck_muscle_calibration_review_scope"),
        sa.CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL AND revoked_by IS NULL AND revocation_reason IS NULL) "
            "OR (status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by IS NOT NULL "
            "AND revocation_reason IS NOT NULL AND length(trim(revocation_reason)) >= 8)",
            name="ck_muscle_calibration_revocation_shape",
        ),
    )
    op.create_index(
        "ix_muscle_calibration_entity_muscle_status",
        "muscle_parameter_calibration_reviews", ["entity_id", "muscle_id", "status"],
    )
    dialect = op.get_bind().dialect.name
    immutable_columns = (
        "muscle_id, entity_id, reviewer_user_id, idempotency_key, parameter_snapshot, "
        "parameter_snapshot_sha256, evidence_manifest, evidence_sha256, reviewer_attestation, "
        "decision, validation_level, review_scope, note, created_at"
    )
    if dialect == "sqlite":
        op.execute(f"""
            CREATE TRIGGER trg_muscle_calibration_evidence_immutable
            BEFORE UPDATE OF {immutable_columns} ON muscle_parameter_calibration_reviews
            BEGIN SELECT RAISE(ABORT, 'Muscle calibration review evidence is immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_calibration_revoke_once
            BEFORE UPDATE OF status, revoked_at, revoked_by, revocation_reason
            ON muscle_parameter_calibration_reviews
            WHEN NOT (
                OLD.status = 'active' AND NEW.status = 'revoked'
                AND OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL
                AND OLD.revoked_by IS NULL AND NEW.revoked_by IS NOT NULL
                AND OLD.revocation_reason IS NULL AND NEW.revocation_reason IS NOT NULL
                    AND length(trim(NEW.revocation_reason)) >= 8
            )
            BEGIN SELECT RAISE(ABORT, 'Muscle calibration review may only be revoked once'); END
        """)
    elif dialect == "postgresql":
        op.execute(f"""
            CREATE FUNCTION guard_muscle_calibration_review_mutation()
            RETURNS trigger AS $mcal$
            BEGIN
                IF ROW(OLD.muscle_id, OLD.entity_id, OLD.reviewer_user_id, OLD.idempotency_key,
                    OLD.parameter_snapshot_sha256, OLD.evidence_sha256, OLD.reviewer_attestation,
                    OLD.decision, OLD.validation_level, OLD.review_scope, OLD.note, OLD.created_at)
                   IS DISTINCT FROM ROW(NEW.muscle_id, NEW.entity_id, NEW.reviewer_user_id, NEW.idempotency_key,
                    NEW.parameter_snapshot_sha256, NEW.evidence_sha256, NEW.reviewer_attestation,
                    NEW.decision, NEW.validation_level, NEW.review_scope, NEW.note, NEW.created_at)
                   OR OLD.parameter_snapshot::text IS DISTINCT FROM NEW.parameter_snapshot::text
                   OR OLD.evidence_manifest::text IS DISTINCT FROM NEW.evidence_manifest::text THEN
                    RAISE EXCEPTION 'Muscle calibration review evidence is immutable';
                END IF;
                IF NOT (
                    OLD.status = 'active' AND NEW.status = 'revoked'
                    AND OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL
                    AND OLD.revoked_by IS NULL AND NEW.revoked_by IS NOT NULL
                    AND OLD.revocation_reason IS NULL AND length(trim(NEW.revocation_reason)) >= 8
                ) AND ROW(OLD.status, OLD.revoked_at, OLD.revoked_by, OLD.revocation_reason)
                    IS DISTINCT FROM ROW(NEW.status, NEW.revoked_at, NEW.revoked_by, NEW.revocation_reason) THEN
                    RAISE EXCEPTION 'Muscle calibration review may only be revoked once';
                END IF;
                RETURN NEW;
            END;
            $mcal$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_calibration_review_guard
            BEFORE UPDATE ON muscle_parameter_calibration_reviews
            FOR EACH ROW EXECUTE FUNCTION guard_muscle_calibration_review_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_calibration_revoke_once")
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_calibration_evidence_immutable")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_calibration_review_guard ON muscle_parameter_calibration_reviews")
        op.execute("DROP FUNCTION IF EXISTS guard_muscle_calibration_review_mutation()")
    op.drop_index("ix_muscle_calibration_entity_muscle_status", table_name="muscle_parameter_calibration_reviews")
    op.drop_table("muscle_parameter_calibration_reviews")
