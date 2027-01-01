"""记录肌肉实验数据文件访问审计事件。"""
from alembic import op
import sqlalchemy as sa

revision = "0061_muscle_experimental_data_access_audit"
down_revision = "0060_muscle_experiment_protocol_validation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_experimental_data_access_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("file_id", sa.String(36), sa.ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("actor_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=True),
        sa.Column("byte_length", sa.BigInteger(), nullable=True),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('file_uploaded', 'file_listed', 'file_downloaded')",
            name="ck_muscle_data_access_action",
        ),
    )
    op.create_index(
        "ix_muscle_data_access_dataset_created",
        "muscle_experimental_data_access_events", ["dataset_id", "created_at"],
    )
    op.create_index(
        "ix_muscle_data_access_actor_created",
        "muscle_experimental_data_access_events", ["actor_user_id", "created_at"],
    )
    op.create_index(
        "ix_muscle_data_access_file_created",
        "muscle_experimental_data_access_events", ["file_id", "created_at"],
    )

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_data_access_no_update
            BEFORE UPDATE ON muscle_experimental_data_access_events
            BEGIN SELECT RAISE(ABORT, 'Muscle experimental data access events are immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_data_access_no_delete
            BEFORE DELETE ON muscle_experimental_data_access_events
            BEGIN SELECT RAISE(ABORT, 'Muscle experimental data access events cannot be deleted'); END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_data_access_event_mutation()
            RETURNS trigger AS $maccess$
            BEGIN
                RAISE EXCEPTION 'Muscle experimental data access events are append-only';
            END;
            $maccess$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_data_access_immutable
            BEFORE UPDATE OR DELETE ON muscle_experimental_data_access_events
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_data_access_event_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_data_access_no_update")
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_data_access_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_muscle_data_access_immutable ON muscle_experimental_data_access_events")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_data_access_event_mutation()")
    op.drop_index("ix_muscle_data_access_file_created", table_name="muscle_experimental_data_access_events")
    op.drop_index("ix_muscle_data_access_actor_created", table_name="muscle_experimental_data_access_events")
    op.drop_index("ix_muscle_data_access_dataset_created", table_name="muscle_experimental_data_access_events")
    op.drop_table("muscle_experimental_data_access_events")
