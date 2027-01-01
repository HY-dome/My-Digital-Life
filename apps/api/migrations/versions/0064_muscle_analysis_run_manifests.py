"""固定肌肉参数分析运行的输入清单与代码/依赖摘要。"""
from alembic import op
import sqlalchemy as sa

revision = "0064_muscle_analysis_run_manifests"
down_revision = "0063_muscle_validation_review_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_parameter_analysis_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("validation_id", sa.String(36), sa.ForeignKey("muscle_parameter_validations.validation_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("owner_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("manifest_schema_version", sa.String(64), nullable=False),
        sa.Column("input_manifest_json", sa.JSON(), nullable=False),
        sa.Column("input_manifest_sha256", sa.String(64), nullable=False),
        sa.Column("analysis_code_commit", sa.String(64), nullable=False),
        sa.Column("dependency_lock_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status = 'prepared'", name="ck_muscle_analysis_run_status"),
        sa.CheckConstraint("length(input_manifest_sha256) = 64", name="ck_muscle_analysis_run_manifest_sha256"),
        sa.CheckConstraint("length(dependency_lock_sha256) = 64", name="ck_muscle_analysis_run_lock_sha256"),
        sa.CheckConstraint("length(analysis_code_commit) IN (40, 64)", name="ck_muscle_analysis_run_commit_length"),
    )
    op.create_index(
        "ix_muscle_analysis_runs_validation_created",
        "muscle_parameter_analysis_runs",
        ["validation_id", "created_at"],
    )
    op.create_index(
        "ix_muscle_analysis_runs_owner_created",
        "muscle_parameter_analysis_runs",
        ["owner_user_id", "created_at"],
    )

    if op.get_bind().dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_run_manifest_immutable
            BEFORE UPDATE ON muscle_parameter_analysis_runs
            BEGIN SELECT RAISE(ABORT, 'Muscle analysis run manifests are immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_run_no_delete
            BEFORE DELETE ON muscle_parameter_analysis_runs
            BEGIN SELECT RAISE(ABORT, 'Muscle analysis run records cannot be deleted'); END
        """)
    elif op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_analysis_run_mutation()
            RETURNS trigger AS $mar$
            BEGIN RAISE EXCEPTION 'Muscle analysis run manifests are immutable'; END;
            $mar$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_run_immutable
            BEFORE UPDATE OR DELETE ON muscle_parameter_analysis_runs
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_analysis_run_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_run_manifest_immutable")
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_run_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_run_immutable ON muscle_parameter_analysis_runs")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_analysis_run_mutation()")
    op.drop_index("ix_muscle_analysis_runs_owner_created", table_name="muscle_parameter_analysis_runs")
    op.drop_index("ix_muscle_analysis_runs_validation_created", table_name="muscle_parameter_analysis_runs")
    op.drop_table("muscle_parameter_analysis_runs")
