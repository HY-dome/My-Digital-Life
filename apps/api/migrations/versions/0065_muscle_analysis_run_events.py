"""分析运行生命周期事件账本（追加写入、哈希链）。"""
from alembic import op
import sqlalchemy as sa

revision = "0065_muscle_analysis_run_events"
down_revision = "0064_muscle_analysis_run_manifests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_parameter_analysis_run_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("muscle_parameter_analysis_runs.run_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(16), nullable=False),
        sa.Column("to_status", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False, server_default=""),
        sa.Column("previous_event_sha256", sa.String(64), nullable=False),
        sa.Column("event_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "sequence", name="uq_muscle_analysis_run_event_sequence"),
        sa.CheckConstraint("sequence > 0", name="ck_muscle_analysis_run_event_sequence"),
        sa.CheckConstraint("length(event_sha256) = 64", name="ck_muscle_analysis_run_event_sha256"),
        sa.CheckConstraint("length(previous_event_sha256) = 64", name="ck_muscle_analysis_run_event_previous_sha256"),
    )
    op.create_index(
        "ix_muscle_analysis_run_events_run_created",
        "muscle_parameter_analysis_run_events", ["run_id", "created_at"],
    )
    if op.get_bind().dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_run_events_no_update
            BEFORE UPDATE ON muscle_parameter_analysis_run_events
            BEGIN SELECT RAISE(ABORT, 'Analysis run events are append-only'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_run_events_no_delete
            BEFORE DELETE ON muscle_parameter_analysis_run_events
            BEGIN SELECT RAISE(ABORT, 'Analysis run events cannot be deleted'); END
        """)
    elif op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_analysis_run_event_mutation()
            RETURNS trigger AS $mar$
            BEGIN RAISE EXCEPTION 'Analysis run events are append-only'; END;
            $mar$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_analysis_run_events_immutable
            BEFORE UPDATE OR DELETE ON muscle_parameter_analysis_run_events
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_analysis_run_event_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_run_events_no_update")
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_run_events_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_analysis_run_events_immutable ON muscle_parameter_analysis_run_events")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_analysis_run_event_mutation()")
    op.drop_index("ix_muscle_analysis_run_events_run_created", table_name="muscle_parameter_analysis_run_events")
    op.drop_table("muscle_parameter_analysis_run_events")
