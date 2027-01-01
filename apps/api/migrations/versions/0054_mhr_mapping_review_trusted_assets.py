"""Bind MHR mapping review versions to four immutable trusted assets."""
from alembic import op
import sqlalchemy as sa

revision = "0054_mhr_mapping_review_trusted_assets"
down_revision = "0053_mhr_trusted_assets"
branch_labels = None
depends_on = None


_ASSET_COLUMNS = (
    "source_model_asset_id",
    "reference_pose_asset_id",
    "target_rig_asset_id",
    "metadata_asset_id",
)


def upgrade():
    for column in _ASSET_COLUMNS:
        # SQLite cannot ALTER TABLE ADD COLUMN with an inline FK. Keep the
        # existing immutable-review triggers intact; enforce equivalent
        # reference integrity with SQLite triggers below.
        op.add_column(
            "mhr_mapping_reviews",
            sa.Column(column, sa.String(length=36), nullable=True),
        )
        op.create_index(f"ix_mhr_mapping_reviews_{column}", "mhr_mapping_reviews", [column])

    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        for column in _ASSET_COLUMNS:
            op.create_foreign_key(
                f"fk_mhr_mapping_reviews_{column}",
                "mhr_mapping_reviews",
                "mhr_trusted_assets",
                [column],
                ["asset_id"],
                ondelete="RESTRICT",
            )
    elif dialect == "postgresql":
        # 0049's evidence trigger predates these four columns. Protect their
        # immutability independently rather than relying on the old function.
        op.execute("""
            CREATE FUNCTION reject_mhr_mapping_review_asset_binding_mutation()
            RETURNS trigger AS $mhr$
            BEGIN
                IF OLD.source_model_asset_id IS DISTINCT FROM NEW.source_model_asset_id
                    OR OLD.reference_pose_asset_id IS DISTINCT FROM NEW.reference_pose_asset_id
                    OR OLD.target_rig_asset_id IS DISTINCT FROM NEW.target_rig_asset_id
                    OR OLD.metadata_asset_id IS DISTINCT FROM NEW.metadata_asset_id THEN
                    RAISE EXCEPTION 'MHR mapping review trusted asset bindings are immutable';
                END IF;
                RETURN NEW;
            END;
            $mhr$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_assets_immutable
            BEFORE UPDATE OF source_model_asset_id, reference_pose_asset_id,
                target_rig_asset_id, metadata_asset_id
            ON mhr_mapping_reviews
            FOR EACH ROW EXECUTE FUNCTION reject_mhr_mapping_review_asset_binding_mutation()
        """)
    elif dialect == "sqlite":
        references = " OR ".join(
            f"(NEW.{column} IS NOT NULL AND NOT EXISTS "
            f"(SELECT 1 FROM mhr_trusted_assets WHERE asset_id = NEW.{column}))"
            for column in _ASSET_COLUMNS
        )
        op.execute(f"""
            CREATE TRIGGER trg_mhr_mapping_review_assets_reference_insert
            BEFORE INSERT ON mhr_mapping_reviews
            WHEN {references}
            BEGIN
                SELECT RAISE(ABORT, 'MHR mapping review trusted asset reference missing');
            END
        """)
        op.execute(f"""
            CREATE TRIGGER trg_mhr_mapping_review_assets_reference_update
            BEFORE UPDATE OF {", ".join(_ASSET_COLUMNS)} ON mhr_mapping_reviews
            WHEN {references}
            BEGIN
                SELECT RAISE(ABORT, 'MHR mapping review trusted asset reference missing');
            END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_trusted_asset_no_delete_when_reviewed
            BEFORE DELETE ON mhr_trusted_assets
            WHEN EXISTS (
                SELECT 1 FROM mhr_mapping_reviews
                WHERE source_model_asset_id = OLD.asset_id
                   OR reference_pose_asset_id = OLD.asset_id
                   OR target_rig_asset_id = OLD.asset_id
                   OR metadata_asset_id = OLD.asset_id
            )
            BEGIN
                SELECT RAISE(ABORT, 'MHR trusted asset is referenced by a mapping review');
            END
        """)
        op.execute("""
            CREATE TRIGGER trg_mhr_mapping_review_assets_immutable
            BEFORE UPDATE OF source_model_asset_id, reference_pose_asset_id,
                target_rig_asset_id, metadata_asset_id
            ON mhr_mapping_reviews
            WHEN OLD.source_model_asset_id IS NOT NEW.source_model_asset_id
              OR OLD.reference_pose_asset_id IS NOT NEW.reference_pose_asset_id
              OR OLD.target_rig_asset_id IS NOT NEW.target_rig_asset_id
              OR OLD.metadata_asset_id IS NOT NEW.metadata_asset_id
            BEGIN
                SELECT RAISE(ABORT, 'MHR mapping review trusted asset bindings are immutable');
            END
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_assets_reference_insert")
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_assets_reference_update")
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_trusted_asset_no_delete_when_reviewed")
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_assets_immutable")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_assets_immutable ON mhr_mapping_reviews")
        op.execute("DROP FUNCTION IF EXISTS reject_mhr_mapping_review_asset_binding_mutation()")
        for column in reversed(_ASSET_COLUMNS):
            op.drop_constraint(
                f"fk_mhr_mapping_reviews_{column}",
                "mhr_mapping_reviews",
                type_="foreignkey",
            )
    for column in reversed(_ASSET_COLUMNS):
        op.drop_index(f"ix_mhr_mapping_reviews_{column}", table_name="mhr_mapping_reviews")
        op.drop_column("mhr_mapping_reviews", column)
