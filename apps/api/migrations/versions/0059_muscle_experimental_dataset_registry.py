"""Add immutable muscle experimental dataset and file registries."""
from alembic import op
import sqlalchemy as sa

revision = "0059_muscle_experimental_dataset_registry"
down_revision = "0058_muscle_calibration_evidence_protection"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_experimental_datasets",
        sa.Column("dataset_id", sa.String(36), primary_key=True),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("owner_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_title", sa.String(512), nullable=False),
        sa.Column("source_authors", sa.JSON(), nullable=False),
        sa.Column("source_doi", sa.String(256), nullable=True),
        sa.Column("source_url", sa.String(2048), nullable=False),
        sa.Column("source_version", sa.String(128), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("license_identifier", sa.String(128), nullable=False),
        sa.Column("license_url", sa.String(2048), nullable=True),
        sa.Column("license_review_status", sa.String(16), nullable=False),
        sa.Column("ethics_statement", sa.Text(), nullable=True),
        sa.Column("consent_statement", sa.Text(), nullable=True),
        sa.Column("privacy_review_status", sa.String(16), nullable=False),
        sa.Column("dataset_scope", sa.Text(), nullable=False),
        sa.Column("target_muscles", sa.JSON(), nullable=False),
        sa.Column("measurement_modalities", sa.JSON(), nullable=False),
        sa.Column("source_manifest_json", sa.JSON(), nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("license_review_status IN ('pending', 'approved', 'restricted', 'rejected')", name="ck_muscle_dataset_license_review_status"),
        sa.CheckConstraint("privacy_review_status IN ('pending', 'approved', 'restricted', 'rejected')", name="ck_muscle_dataset_privacy_review_status"),
        sa.CheckConstraint("status IN ('draft', 'source_reviewed', 'available', 'restricted', 'withdrawn')", name="ck_muscle_dataset_status"),
        sa.CheckConstraint("length(manifest_sha256) = 64", name="ck_muscle_dataset_manifest_sha256"),
    )
    op.create_index("ix_muscle_dataset_entity_status", "muscle_experimental_datasets", ["entity_id", "status"])
    op.create_index("ix_muscle_dataset_doi", "muscle_experimental_datasets", ["source_doi"])

    op.create_table(
        "muscle_experimental_data_files",
        sa.Column("file_id", sa.String(36), primary_key=True),
        sa.Column("ingested_by_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("file_role", sa.String(32), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_length", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.String(255), nullable=True),
        sa.Column("content_encoding", sa.String(64), nullable=True),
        sa.Column("derived_from_file_id", sa.String(36), sa.ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("processing_code_commit", sa.String(64), nullable=True),
        sa.Column("processing_parameters_json", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("file_role IN ('raw_measurement', 'protocol', 'calibration', 'metadata', 'processed_derivative', 'analysis_code')", name="ck_muscle_data_file_role"),
        sa.CheckConstraint("status IN ('active', 'superseded', 'restricted', 'revoked')", name="ck_muscle_data_file_status"),
        sa.CheckConstraint("byte_length > 0", name="ck_muscle_data_file_byte_length"),
        sa.CheckConstraint("length(sha256) = 64", name="ck_muscle_data_file_sha256"),
    )
    op.create_index("ix_muscle_data_file_dataset_status", "muscle_experimental_data_files", ["dataset_id", "status"])
    op.create_index("ix_muscle_data_file_sha256", "muscle_experimental_data_files", ["sha256"])

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_dataset_no_delete
            BEFORE DELETE ON muscle_experimental_datasets
            BEGIN SELECT RAISE(ABORT, 'Muscle experimental dataset records cannot be deleted'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_dataset_identity_immutable
            BEFORE UPDATE OF entity_id, owner_user_id, source_title, source_authors, source_doi,
                source_url, source_version, published_at, retrieved_at, created_at, license_identifier, license_url,
                ethics_statement, consent_statement, dataset_scope, target_muscles,
                measurement_modalities, source_manifest_json, manifest_sha256
            ON muscle_experimental_datasets
            BEGIN SELECT RAISE(ABORT, 'Muscle experimental dataset identity is immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_data_file_no_delete
            BEFORE DELETE ON muscle_experimental_data_files
            BEGIN SELECT RAISE(ABORT, 'Muscle experimental data files cannot be deleted'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_data_file_identity_immutable
            BEFORE UPDATE OF ingested_by_user_id, dataset_id, original_filename, file_role, storage_key, sha256,
                byte_length, media_type, content_encoding, derived_from_file_id,
                processing_code_commit, processing_parameters_json, created_at
            ON muscle_experimental_data_files
            BEGIN SELECT RAISE(ABORT, 'Muscle experimental data file identity is immutable'); END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_dataset_delete()
            RETURNS trigger AS $mexp$
            BEGIN RAISE EXCEPTION 'Muscle experimental dataset records cannot be deleted'; END;
            $mexp$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_dataset_no_delete
            BEFORE DELETE ON muscle_experimental_datasets
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_dataset_delete()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_dataset_identity_update()
            RETURNS trigger AS $mexp$
            BEGIN
                IF ROW(NEW.entity_id, NEW.owner_user_id, NEW.source_title, NEW.source_authors::text,
                    NEW.source_doi, NEW.source_url, NEW.source_version, NEW.published_at, NEW.retrieved_at, NEW.created_at,
                    NEW.license_identifier, NEW.license_url, NEW.ethics_statement,
                    NEW.consent_statement, NEW.dataset_scope, NEW.target_muscles::text,
                    NEW.measurement_modalities::text, NEW.source_manifest_json::text, NEW.manifest_sha256)
                   IS DISTINCT FROM
                   ROW(OLD.entity_id, OLD.owner_user_id, OLD.source_title, OLD.source_authors::text,
                    OLD.source_doi, OLD.source_url, OLD.source_version, OLD.published_at, OLD.retrieved_at, OLD.created_at,
                    OLD.license_identifier, OLD.license_url, OLD.ethics_statement,
                    OLD.consent_statement, OLD.dataset_scope, OLD.target_muscles::text,
                    OLD.measurement_modalities::text, OLD.source_manifest_json::text, OLD.manifest_sha256)
                THEN RAISE EXCEPTION 'Muscle experimental dataset identity is immutable'; END IF;
                RETURN NEW;
            END;
            $mexp$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_dataset_identity_immutable
            BEFORE UPDATE ON muscle_experimental_datasets
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_dataset_identity_update()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_data_file_mutation()
            RETURNS trigger AS $mexp$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'Muscle experimental data files cannot be deleted';
                END IF;
                IF ROW(NEW.ingested_by_user_id, NEW.dataset_id, NEW.original_filename, NEW.file_role, NEW.storage_key,
                    NEW.sha256, NEW.byte_length, NEW.media_type, NEW.content_encoding,
                    NEW.derived_from_file_id, NEW.processing_code_commit, NEW.processing_parameters_json::text, NEW.created_at)
                   IS DISTINCT FROM
                   ROW(OLD.ingested_by_user_id, OLD.dataset_id, OLD.original_filename, OLD.file_role, OLD.storage_key,
                    OLD.sha256, OLD.byte_length, OLD.media_type, OLD.content_encoding,
                    OLD.derived_from_file_id, OLD.processing_code_commit, OLD.processing_parameters_json::text, OLD.created_at)
                THEN RAISE EXCEPTION 'Muscle experimental data file identity is immutable'; END IF;
                RETURN NEW;
            END;
            $mexp$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_data_file_identity_immutable
            BEFORE UPDATE OR DELETE ON muscle_experimental_data_files
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_data_file_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for trigger in (
            "trg_muscle_data_file_identity_immutable",
            "trg_muscle_data_file_no_delete",
            "trg_muscle_dataset_identity_immutable",
            "trg_muscle_dataset_no_delete",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    elif dialect == "postgresql":
        for trigger, table in (
            ("trg_muscle_data_file_identity_immutable", "muscle_experimental_data_files"),
            ("trg_muscle_dataset_identity_immutable", "muscle_experimental_datasets"),
            ("trg_muscle_dataset_no_delete", "muscle_experimental_datasets"),
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_data_file_mutation()")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_dataset_identity_update()")
        op.execute("DROP FUNCTION IF EXISTS reject_muscle_dataset_delete()")
    op.drop_index("ix_muscle_data_file_sha256", table_name="muscle_experimental_data_files")
    op.drop_index("ix_muscle_data_file_dataset_status", table_name="muscle_experimental_data_files")
    op.drop_table("muscle_experimental_data_files")
    op.drop_index("ix_muscle_dataset_doi", table_name="muscle_experimental_datasets")
    op.drop_index("ix_muscle_dataset_entity_status", table_name="muscle_experimental_datasets")
    op.drop_table("muscle_experimental_datasets")
