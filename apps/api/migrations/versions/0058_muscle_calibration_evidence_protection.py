"""Protect muscle calibration review evidence from deletion and duplicates."""
from alembic import op
import sqlalchemy as sa

revision = "0058_muscle_calibration_evidence_protection"
down_revision = "0057_muscle_parameter_calibration_reviews"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    dialect = bind.dialect.name
    duplicate = bind.execute(sa.text("""
        SELECT muscle_id, parameter_snapshot_sha256, evidence_sha256, COUNT(*) AS n
        FROM muscle_parameter_calibration_reviews
        WHERE status = 'active' AND decision = 'approved'
        GROUP BY muscle_id, parameter_snapshot_sha256, evidence_sha256
        HAVING COUNT(*) > 1
        LIMIT 1
    """)).first()
    if duplicate is not None:
        raise RuntimeError(
            "Duplicate active approved muscle calibration evidence exists; "
            "reconcile records before applying migration 0058."
        )
    op.create_index(
        "uq_muscle_calibration_active_approved_evidence",
        "muscle_parameter_calibration_reviews",
        ["muscle_id", "parameter_snapshot_sha256", "evidence_sha256"],
        unique=True,
        sqlite_where=sa.text("status = 'active' AND decision = 'approved'"),
        postgresql_where=sa.text("status = 'active' AND decision = 'approved'"),
    )
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_calibration_review_no_delete
            BEFORE DELETE ON muscle_parameter_calibration_reviews
            BEGIN SELECT RAISE(ABORT, 'Muscle calibration review evidence cannot be deleted'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_profile_no_delete_with_calibration
            BEFORE DELETE ON muscle_profiles
            WHEN EXISTS (
                SELECT 1 FROM muscle_parameter_calibration_reviews r
                WHERE r.muscle_id = OLD.muscle_id
            )
            BEGIN SELECT RAISE(ABORT, 'Muscle profile has retained calibration review evidence'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_life_no_delete_with_muscle_calibration
            BEFORE DELETE ON lives
            WHEN EXISTS (
                SELECT 1 FROM muscle_parameter_calibration_reviews r
                WHERE r.entity_id = OLD.entity_id
            )
            BEGIN SELECT RAISE(ABORT, 'Life has retained muscle calibration review evidence'); END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_calibration_review_delete()
            RETURNS trigger AS $mcal$
            BEGIN
                RAISE EXCEPTION 'Muscle calibration review evidence cannot be deleted';
            END;
            $mcal$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_calibration_review_no_delete
            BEFORE DELETE ON muscle_parameter_calibration_reviews
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_calibration_review_delete()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_profile_delete_with_calibration()
            RETURNS trigger AS $mcal$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM muscle_parameter_calibration_reviews r
                    WHERE r.muscle_id = OLD.muscle_id
                ) THEN
                    RAISE EXCEPTION 'Muscle profile has retained calibration review evidence';
                END IF;
                RETURN OLD;
            END;
            $mcal$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_profile_no_delete_with_calibration
            BEFORE DELETE ON muscle_profiles
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_profile_delete_with_calibration()
        """)
        op.execute("""
            CREATE FUNCTION reject_life_delete_with_muscle_calibration()
            RETURNS trigger AS $mcal$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM muscle_parameter_calibration_reviews r
                    WHERE r.entity_id = OLD.entity_id
                ) THEN
                    RAISE EXCEPTION 'Life has retained muscle calibration review evidence';
                END IF;
                RETURN OLD;
            END;
            $mcal$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_life_no_delete_with_muscle_calibration
            BEFORE DELETE ON lives
            FOR EACH ROW EXECUTE FUNCTION reject_life_delete_with_muscle_calibration()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for trigger in (
            "trg_life_no_delete_with_muscle_calibration",
            "trg_muscle_profile_no_delete_with_calibration",
            "trg_muscle_calibration_review_no_delete",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    elif dialect == "postgresql":
        for trigger, table, function in (
            ("trg_life_no_delete_with_muscle_calibration", "lives", "reject_life_delete_with_muscle_calibration"),
            ("trg_muscle_profile_no_delete_with_calibration", "muscle_profiles", "reject_muscle_profile_delete_with_calibration"),
            ("trg_muscle_calibration_review_no_delete", "muscle_parameter_calibration_reviews", "reject_muscle_calibration_review_delete"),
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
            op.execute(f"DROP FUNCTION IF EXISTS {function}()")
    op.drop_index(
        "uq_muscle_calibration_active_approved_evidence",
        table_name="muscle_parameter_calibration_reviews",
    )
