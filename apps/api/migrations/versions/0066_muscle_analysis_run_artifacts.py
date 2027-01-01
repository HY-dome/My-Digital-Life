"""肌肉参数分析运行结果产物目录与不可变约束。"""
from alembic import op
import sqlalchemy as sa

revision = "0066_muscle_analysis_run_artifacts"
down_revision = "0065_muscle_analysis_run_events"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_parameter_analysis_run_artifacts",
        sa.Column("artifact_id", sa.String(36), primary_key=True),
        sa.Column(
            "run_id", sa.String(36),
            sa.ForeignKey("muscle_parameter_analysis_runs.run_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("artifact_role", sa.String(32), nullable=False),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(128), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_length", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.String(255), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by_actor_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "run_id", "artifact_role", "sha256",
            name="uq_muscle_analysis_artifact_run_role_sha256",
        ),
        sa.CheckConstraint(
            "length(sha256) = 64",
            name="ck_muscle_analysis_artifact_sha256",
        ),
        sa.CheckConstraint(
            "byte_length > 0",
            name="ck_muscle_analysis_artifact_byte_length",
        ),
    )
    op.create_index(
        "ix_muscle_analysis_artifacts_run_role_created",
        "muscle_parameter_analysis_run_artifacts",
        ["run_id", "artifact_role", "created_at"],
    )
    if op.get_bind().dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_artifacts_no_update
            BEFORE UPDATE ON muscle_parameter_analysis_run_artifacts
            BEGIN SELECT RAISE(ABORT, 'Analysis run artifacts are immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_artifacts_no_delete
            BEFORE DELETE ON muscle_parameter_analysis_run_artifacts
            BEGIN SELECT RAISE(ABORT, 'Analysis run artifacts cannot be deleted'); END
        """)
    elif op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_analysis_artifact_mutation()
            RETURNS trigger AS $mar$
            BEGIN RAISE EXCEPTION 'Analysis run artifacts are immutable'; END;
            $mar$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_artifacts_immutable
            BEFORE UPDATE OR DELETE ON muscle_parameter_analysis_run_artifacts
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_analysis_artifact_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_artifacts_no_update")
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_artifacts_no_delete")
    elif dialect == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_muscle_analysis_artifacts_immutable "
            "ON muscle_parameter_analysis_run_artifacts"
        )
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_analysis_artifact_mutation()")
    op.drop_index(
        "ix_muscle_analysis_artifacts_run_role_created",
        table_name="muscle_parameter_analysis_run_artifacts",
    )
    op.drop_table("muscle_parameter_analysis_run_artifacts")
