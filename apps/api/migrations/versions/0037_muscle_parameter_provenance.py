"""Record provenance and calibration state for muscle parameters."""
from alembic import op
import sqlalchemy as sa

revision = "0037_muscle_parameter_provenance"
down_revision = "0036_agent_prop_outcomes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.add_column(sa.Column("parameter_source_type", sa.String(length=24), nullable=False, server_default="assumed"))
        batch.add_column(sa.Column("parameter_source_name", sa.String(length=240), nullable=True))
        batch.add_column(sa.Column("parameter_source_version", sa.String(length=120), nullable=True))
        batch.add_column(sa.Column("parameter_source_locator", sa.String(length=1000), nullable=True))
        batch.add_column(sa.Column("parameter_source_license", sa.String(length=240), nullable=True))
        batch.add_column(sa.Column("parameter_source_sha256", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("calibration_status", sa.String(length=24), nullable=False, server_default="not_calibrated"))
        batch.create_check_constraint(
            "ck_muscle_source_type",
            "parameter_source_type IN ('assumed', 'literature', 'measured')",
        )
        batch.create_check_constraint(
            "ck_muscle_calibration_status",
            "calibration_status IN ('not_calibrated', 'pending_review')",
        )
        batch.alter_column("parameter_source_type", server_default=None)
        batch.alter_column("calibration_status", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("muscle_profiles") as batch:
        batch.drop_constraint("ck_muscle_calibration_status", type_="check")
        batch.drop_constraint("ck_muscle_source_type", type_="check")
        batch.drop_column("calibration_status")
        batch.drop_column("parameter_source_sha256")
        batch.drop_column("parameter_source_license")
        batch.drop_column("parameter_source_locator")
        batch.drop_column("parameter_source_version")
        batch.drop_column("parameter_source_name")
        batch.drop_column("parameter_source_type")
