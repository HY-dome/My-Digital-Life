"""将 MHR Rig 与审核凭证/可信目标资产建立一次性不可变绑定。"""
from alembic import op
import sqlalchemy as sa

revision = "0056_mhr_rig_review_binding"
down_revision = "0055_mhr_review_credentials"
branch_labels = None
depends_on = None


def upgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        columns = [
            sa.Column("mapping_review_id", sa.String(36), sa.ForeignKey("mhr_mapping_reviews.review_id", ondelete="RESTRICT"), nullable=True),
            sa.Column("mapping_credential_id", sa.String(36), sa.ForeignKey("mhr_review_credentials.credential_id", ondelete="RESTRICT"), nullable=True),
            sa.Column("target_rig_asset_id", sa.String(36), sa.ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"), nullable=True),
        ]
    else:
        # SQLite's ALTER TABLE ADD COLUMN cannot safely add these FK constraints.
        # Runtime service checks and migration triggers enforce cross-table binding.
        columns = [
            sa.Column("mapping_review_id", sa.String(36), nullable=True),
            sa.Column("mapping_credential_id", sa.String(36), nullable=True),
            sa.Column("target_rig_asset_id", sa.String(36), nullable=True),
        ]
    columns.extend([
        sa.Column("target_rig_asset_sha256", sa.String(64), nullable=True),
        sa.Column("mapping_document_sha256", sa.String(64), nullable=True),
        sa.Column("rig_definition_sha256", sa.String(64), nullable=True),
    ])
    for column in columns:
        op.add_column("body_rigs", column)

    all_or_none = (
        "(mapping_review_id IS NULL AND mapping_credential_id IS NULL AND target_rig_asset_id IS NULL "
        "AND target_rig_asset_sha256 IS NULL AND mapping_document_sha256 IS NULL AND rig_definition_sha256 IS NULL) "
        "OR (mapping_review_id IS NOT NULL AND mapping_credential_id IS NOT NULL AND target_rig_asset_id IS NOT NULL "
        "AND length(target_rig_asset_sha256) = 64 AND length(mapping_document_sha256) = 64 "
        "AND length(rig_definition_sha256) = 64)"
    )
    if dialect == "postgresql":
        op.create_check_constraint(
            "ck_body_rig_mhr_review_binding_all_or_none", "body_rigs", all_or_none,
        )
        op.execute("""
            CREATE FUNCTION reject_body_rig_mhr_binding_mutation()
            RETURNS trigger AS $mhr$
            BEGIN
                IF OLD.mapping_credential_id IS NOT NULL AND (
                    OLD.mapping_review_id IS DISTINCT FROM NEW.mapping_review_id
                    OR OLD.mapping_credential_id IS DISTINCT FROM NEW.mapping_credential_id
                    OR OLD.target_rig_asset_id IS DISTINCT FROM NEW.target_rig_asset_id
                    OR OLD.target_rig_asset_sha256 IS DISTINCT FROM NEW.target_rig_asset_sha256
                    OR OLD.mapping_document_sha256 IS DISTINCT FROM NEW.mapping_document_sha256
                    OR OLD.rig_definition_sha256 IS DISTINCT FROM NEW.rig_definition_sha256
                ) THEN
                    RAISE EXCEPTION 'MHR Rig review binding is immutable';
                END IF;
                IF NEW.mapping_credential_id IS NOT NULL AND (
                    NOT EXISTS (SELECT 1 FROM mhr_mapping_reviews r
                        WHERE r.review_id = NEW.mapping_review_id AND r.entity_id = NEW.entity_id)
                    OR NOT EXISTS (SELECT 1 FROM mhr_review_credentials c
                        WHERE c.credential_id = NEW.mapping_credential_id
                        AND c.review_id = NEW.mapping_review_id AND c.entity_id = NEW.entity_id)
                    OR NOT EXISTS (SELECT 1 FROM mhr_trusted_assets a
                        WHERE a.asset_id = NEW.target_rig_asset_id
                        AND a.entity_id = NEW.entity_id AND a.asset_kind = 'target_rig')
                ) THEN
                    RAISE EXCEPTION 'MHR Rig binding references do not match';
                END IF;
                RETURN NEW;
            END;
            $mhr$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_body_rig_mhr_binding_immutable
            BEFORE INSERT OR UPDATE ON body_rigs
            FOR EACH ROW EXECUTE FUNCTION reject_body_rig_mhr_binding_mutation()
        """)
    elif dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_body_rig_mhr_binding_shape_insert
            BEFORE INSERT ON body_rigs
            WHEN NOT (
                (NEW.mapping_review_id IS NULL AND NEW.mapping_credential_id IS NULL
                 AND NEW.target_rig_asset_id IS NULL AND NEW.target_rig_asset_sha256 IS NULL
                 AND NEW.mapping_document_sha256 IS NULL AND NEW.rig_definition_sha256 IS NULL)
                OR
                (NEW.mapping_review_id IS NOT NULL AND NEW.mapping_credential_id IS NOT NULL
                 AND NEW.target_rig_asset_id IS NOT NULL AND length(NEW.target_rig_asset_sha256) = 64
                 AND length(NEW.mapping_document_sha256) = 64 AND length(NEW.rig_definition_sha256) = 64)
            )
            BEGIN SELECT RAISE(ABORT, 'MHR Rig binding fields must be all null or complete'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_body_rig_mhr_binding_shape_update
            BEFORE UPDATE OF mapping_review_id, mapping_credential_id, target_rig_asset_id,
                target_rig_asset_sha256, mapping_document_sha256, rig_definition_sha256 ON body_rigs
            WHEN NOT (
                (NEW.mapping_review_id IS NULL AND NEW.mapping_credential_id IS NULL
                 AND NEW.target_rig_asset_id IS NULL AND NEW.target_rig_asset_sha256 IS NULL
                 AND NEW.mapping_document_sha256 IS NULL AND NEW.rig_definition_sha256 IS NULL)
                OR
                (NEW.mapping_review_id IS NOT NULL AND NEW.mapping_credential_id IS NOT NULL
                 AND NEW.target_rig_asset_id IS NOT NULL AND length(NEW.target_rig_asset_sha256) = 64
                 AND length(NEW.mapping_document_sha256) = 64 AND length(NEW.rig_definition_sha256) = 64)
            )
            BEGIN SELECT RAISE(ABORT, 'MHR Rig binding fields must be all null or complete'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_body_rig_mhr_binding_immutable
            BEFORE UPDATE OF mapping_review_id, mapping_credential_id, target_rig_asset_id,
                target_rig_asset_sha256, mapping_document_sha256, rig_definition_sha256
            ON body_rigs
            WHEN OLD.mapping_credential_id IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'MHR Rig review binding is immutable'); END
        """)
        reference_predicate = """
            NOT EXISTS (SELECT 1 FROM mhr_mapping_reviews r
                WHERE r.review_id = NEW.mapping_review_id AND r.entity_id = NEW.entity_id)
            OR NOT EXISTS (SELECT 1 FROM mhr_review_credentials c
                WHERE c.credential_id = NEW.mapping_credential_id
                AND c.review_id = NEW.mapping_review_id AND c.entity_id = NEW.entity_id)
            OR NOT EXISTS (SELECT 1 FROM mhr_trusted_assets a
                WHERE a.asset_id = NEW.target_rig_asset_id
                AND a.entity_id = NEW.entity_id AND a.asset_kind = 'target_rig')
        """
        op.execute(f"""
            CREATE TRIGGER trg_body_rig_mhr_binding_reference_insert
            BEFORE INSERT ON body_rigs
            WHEN NEW.mapping_credential_id IS NOT NULL AND ({reference_predicate})
            BEGIN SELECT RAISE(ABORT, 'MHR Rig binding references do not match'); END
        """)
        op.execute(f"""
            CREATE TRIGGER trg_body_rig_mhr_binding_reference_check
            BEFORE UPDATE OF mapping_credential_id, mapping_review_id, target_rig_asset_id ON body_rigs
            WHEN NEW.mapping_credential_id IS NOT NULL AND ({reference_predicate})
            BEGIN SELECT RAISE(ABORT, 'MHR Rig binding references do not match'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_review_credential_no_bound_delete
            BEFORE DELETE ON mhr_review_credentials
            WHEN EXISTS (SELECT 1 FROM body_rigs WHERE mapping_credential_id = OLD.credential_id)
            BEGIN SELECT RAISE(ABORT, 'MHR review credential is bound to a Rig'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_no_bound_delete
            BEFORE DELETE ON mhr_mapping_reviews
            WHEN EXISTS (SELECT 1 FROM body_rigs WHERE mapping_review_id = OLD.review_id)
            BEGIN SELECT RAISE(ABORT, 'MHR mapping review is bound to a Rig'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_target_asset_no_bound_delete
            BEFORE DELETE ON mhr_trusted_assets
            WHEN EXISTS (SELECT 1 FROM body_rigs WHERE target_rig_asset_id = OLD.asset_id)
            BEGIN SELECT RAISE(ABORT, 'MHR target Rig asset is bound to a Rig'); END
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for trigger in (
            "trg_mhr_target_asset_no_bound_delete",
            "trg_mhr_mapping_review_no_bound_delete",
            "trg_mhr_review_credential_no_bound_delete",
            "trg_body_rig_mhr_binding_reference_check",
            "trg_body_rig_mhr_binding_reference_insert",
            "trg_body_rig_mhr_binding_immutable",
            "trg_body_rig_mhr_binding_shape_update",
            "trg_body_rig_mhr_binding_shape_insert",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_body_rig_mhr_binding_immutable ON body_rigs")
        op.execute("DROP FUNCTION IF EXISTS reject_body_rig_mhr_binding_mutation()")
        op.drop_constraint("ck_body_rig_mhr_review_binding_all_or_none", "body_rigs", type_="check")
    for name in ("rig_definition_sha256", "mapping_document_sha256",
                 "target_rig_asset_sha256", "target_rig_asset_id",
                 "mapping_credential_id", "mapping_review_id"):
        op.drop_column("body_rigs", name)
