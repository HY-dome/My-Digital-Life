"""Add scoped MHR reviewer grants and immutable mapping review submissions."""

from alembic import op
import sqlalchemy as sa

revision = "0049_mhr_mapping_reviews"
down_revision = "0048_camera_clock_sync"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mhr_reviewer_grants",
        sa.Column("grant_id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("model_family", sa.String(length=256), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("granted_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("grant_reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_mhr_reviewer_grant_status"),
    )
    op.create_index(
        "ix_mhr_reviewer_grants_user_scope_status",
        "mhr_reviewer_grants",
        ["user_id", "model_family", "status"],
    )

    op.create_table(
        "mhr_mapping_reviews",
        sa.Column("review_id", sa.String(length=36), primary_key=True),
        sa.Column("entity_id", sa.String(length=36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("model_family", sa.String(length=256), nullable=False),
        sa.Column("document_revision", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("mapping_document_json", sa.Text(), nullable=False),
        sa.Column("mapping_document_sha256", sa.String(length=64), nullable=False),
        sa.Column("source_model_sha256", sa.String(length=64), nullable=False),
        sa.Column("source_reference_pose_sha256", sa.String(length=64), nullable=False),
        sa.Column("target_rig_sha256", sa.String(length=64), nullable=False),
        sa.Column("metadata_revision", sa.String(length=128), nullable=False),
        sa.Column("submitted_by", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("entity_id", "model_family", "document_revision", name="uq_mhr_mapping_review_revision"),
        sa.CheckConstraint("document_revision >= 1", name="ck_mhr_mapping_review_revision"),
        sa.CheckConstraint("decision IN ('pending', 'approved', 'rejected', 'revoked')", name="ck_mhr_mapping_review_decision"),
        sa.CheckConstraint("length(mapping_document_sha256) = 64", name="ck_mhr_mapping_review_document_sha"),
        sa.CheckConstraint("length(source_model_sha256) = 64", name="ck_mhr_mapping_review_source_sha"),
        sa.CheckConstraint("length(source_reference_pose_sha256) = 64", name="ck_mhr_mapping_review_reference_sha"),
        sa.CheckConstraint("length(target_rig_sha256) = 64", name="ck_mhr_mapping_review_target_sha"),
    )
    op.create_index(
        "ix_mhr_mapping_reviews_entity_model_created",
        "mhr_mapping_reviews",
        ["entity_id", "model_family", "created_at"],
    )
    op.create_index(
        "ix_mhr_mapping_reviews_decision_created",
        "mhr_mapping_reviews",
        ["decision", "created_at"],
    )
    op.create_table(
        "mhr_mapping_review_events",
        sa.Column("event_id", sa.String(length=36), primary_key=True),
        sa.Column("review_id", sa.String(length=36), sa.ForeignKey("mhr_mapping_reviews.review_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("review_id", "event_sequence", name="uq_mhr_mapping_review_event_sequence"),
        sa.CheckConstraint("event_sequence >= 1", name="ck_mhr_mapping_review_event_sequence"),
        sa.CheckConstraint("event_type IN ('submitted', 'approved', 'rejected', 'revoked')", name="ck_mhr_mapping_review_event_type"),
    )
    op.create_index(
        "ix_mhr_mapping_review_events_review_created",
        "mhr_mapping_review_events",
        ["review_id", "created_at"],
    )

    # 审核事件是审计轨迹，只允许追加；分别为 SQLite 与 PostgreSQL
    # 安装数据库级 UPDATE/DELETE 防护，不能只依赖应用层约定。
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_mhr_review_events_no_update
            BEFORE UPDATE ON mhr_mapping_review_events
            BEGIN
                SELECT RAISE(ABORT, 'MHR review events are append-only');
            END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_review_events_no_delete
            BEFORE DELETE ON mhr_mapping_review_events
            BEGIN
                SELECT RAISE(ABORT, 'MHR review events are append-only');
            END
        """)
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_evidence_immutable
            BEFORE UPDATE OF entity_id, model_family, document_revision,
                mapping_document_json, mapping_document_sha256,
                source_model_sha256, source_reference_pose_sha256,
                target_rig_sha256, metadata_revision, submitted_by, created_at
            ON mhr_mapping_reviews
            BEGIN
                SELECT RAISE(ABORT, 'MHR mapping review evidence is immutable');
            END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_no_delete
            BEFORE DELETE ON mhr_mapping_reviews
            BEGIN
                SELECT RAISE(ABORT, 'MHR mapping review records cannot be deleted');
            END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_mhr_mapping_review_evidence_mutation()
            RETURNS trigger AS $mhr$
            BEGIN
                IF OLD.entity_id IS DISTINCT FROM NEW.entity_id
                    OR OLD.model_family IS DISTINCT FROM NEW.model_family
                    OR OLD.document_revision IS DISTINCT FROM NEW.document_revision
                    OR OLD.mapping_document_json IS DISTINCT FROM NEW.mapping_document_json
                    OR OLD.mapping_document_sha256 IS DISTINCT FROM NEW.mapping_document_sha256
                    OR OLD.source_model_sha256 IS DISTINCT FROM NEW.source_model_sha256
                    OR OLD.source_reference_pose_sha256 IS DISTINCT FROM NEW.source_reference_pose_sha256
                    OR OLD.target_rig_sha256 IS DISTINCT FROM NEW.target_rig_sha256
                    OR OLD.metadata_revision IS DISTINCT FROM NEW.metadata_revision
                    OR OLD.submitted_by IS DISTINCT FROM NEW.submitted_by
                    OR OLD.created_at IS DISTINCT FROM NEW.created_at THEN
                    RAISE EXCEPTION 'MHR mapping review evidence is immutable';
                END IF;
                RETURN NEW;
            END;
            $mhr$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE FUNCTION reject_mhr_mapping_review_delete()
            RETURNS trigger AS $mhr$
            BEGIN
                RAISE EXCEPTION 'MHR mapping review records cannot be deleted';
            END;
            $mhr$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_evidence_immutable
            BEFORE UPDATE ON mhr_mapping_reviews
            FOR EACH ROW EXECUTE FUNCTION reject_mhr_mapping_review_evidence_mutation()
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_no_delete
            BEFORE DELETE ON mhr_mapping_reviews
            FOR EACH ROW EXECUTE FUNCTION reject_mhr_mapping_review_delete()
        """)

    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_mhr_review_event_mutation()
            RETURNS trigger AS $mhr$
            BEGIN
                RAISE EXCEPTION 'MHR review events are append-only';
            END;
            $mhr$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_review_events_no_update_delete
            BEFORE UPDATE OR DELETE ON mhr_mapping_review_events
            FOR EACH ROW EXECUTE FUNCTION reject_mhr_review_event_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_review_events_no_update")
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_review_events_no_delete")
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_evidence_immutable")
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_evidence_immutable ON mhr_mapping_reviews")
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_no_delete ON mhr_mapping_reviews")
        op.execute("DROP FUNCTION IF EXISTS reject_mhr_mapping_review_evidence_mutation()")
        op.execute("DROP FUNCTION IF EXISTS reject_mhr_mapping_review_delete()")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_review_events_no_update_delete ON mhr_mapping_review_events")
        op.execute("DROP FUNCTION IF EXISTS reject_mhr_review_event_mutation()")
    op.drop_index("ix_mhr_mapping_review_events_review_created", table_name="mhr_mapping_review_events")
    op.drop_table("mhr_mapping_review_events")
    op.drop_index("ix_mhr_mapping_reviews_decision_created", table_name="mhr_mapping_reviews")
    op.drop_index("ix_mhr_mapping_reviews_entity_model_created", table_name="mhr_mapping_reviews")
    op.drop_table("mhr_mapping_reviews")
    op.drop_index("ix_mhr_reviewer_grants_user_scope_status", table_name="mhr_reviewer_grants")
    op.drop_table("mhr_reviewer_grants")
