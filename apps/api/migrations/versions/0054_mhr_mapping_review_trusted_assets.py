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
        op.add_column(
            "mhr_mapping_reviews",
            sa.Column(column, sa.String(length=36),
                      sa.ForeignKey("mhr_trusted_assets.asset_id", ondelete="RESTRICT"),
                      nullable=True),
        )
        op.create_index(f"ix_mhr_mapping_reviews_{column}", "mhr_mapping_reviews", [column])

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        columns = ", ".join(_ASSET_COLUMNS)
        op.execute(f"""
            CREATE TRIGGER trg_mhr_mapping_review_assets_immutable
            BEFORE UPDATE OF {columns} ON mhr_mapping_reviews
            WHEN OLD.source_model_asset_id IS NOT NEW.source_model_asset_id
              OR OLD.reference_pose_asset_id IS NOT NEW.reference_pose_asset_id
              OR OLD.target_rig_asset_id IS NOT NEW.target_rig_asset_id
              OR OLD.metadata_asset_id IS NOT NEW.metadata_asset_id
            BEGIN
                SELECT RAISE(ABORT, 'MHR mapping review trusted asset bindings are immutable');
            END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_mhr_mapping_review_asset_mutation()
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
            BEFORE UPDATE ON mhr_mapping_reviews
            FOR EACH ROW EXECUTE FUNCTION reject_mhr_mapping_review_asset_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_assets_immutable")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_mhr_mapping_review_assets_immutable ON mhr_mapping_reviews")
        op.execute("DROP FUNCTION IF EXISTS reject_mhr_mapping_review_asset_mutation()")
    for column in reversed(_ASSET_COLUMNS):
        op.drop_index(f"ix_mhr_mapping_reviews_{column}", table_name="mhr_mapping_reviews")
        op.drop_column("mhr_mapping_reviews", column)
