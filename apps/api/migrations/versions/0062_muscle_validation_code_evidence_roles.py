"""扩展肌肉参数验证证据角色，固定分析代码与依赖锁文件。"""
from alembic import op
import sqlalchemy as sa

revision = "0062_muscle_validation_code_evidence_roles"
down_revision = "0061_muscle_experimental_data_access_audit"
branch_labels = None
depends_on = None


def upgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        with op.batch_alter_table("muscle_parameter_validation_files") as batch:
            batch.drop_constraint("ck_muscle_validation_file_role", type_="check")
            batch.create_check_constraint(
                "ck_muscle_validation_file_role",
                "evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration', 'analysis_code', 'dependency_lock')",
            )
    elif dialect == "postgresql":
        op.drop_constraint(
            "ck_muscle_validation_file_role",
            "muscle_parameter_validation_files",
            type_="check",
        )
        op.create_check_constraint(
            "ck_muscle_validation_file_role",
            "muscle_parameter_validation_files",
            "evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration', 'analysis_code', 'dependency_lock')",
        )


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        connection = op.get_bind()
        linked = connection.execute(sa.text("""
            SELECT count(*) FROM muscle_parameter_validation_files
            WHERE evidence_role IN ('analysis_code', 'dependency_lock')
        """)).scalar_one()
        if linked:
            raise RuntimeError("Cannot downgrade while code/lock evidence links exist")
        with op.batch_alter_table("muscle_parameter_validation_files") as batch:
            batch.drop_constraint("ck_muscle_validation_file_role", type_="check")
            batch.create_check_constraint(
                "ck_muscle_validation_file_role",
                "evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration')",
            )
    elif dialect == "postgresql":
        op.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM muscle_parameter_validation_files
                    WHERE evidence_role IN ('analysis_code', 'dependency_lock')
                ) THEN
                    RAISE EXCEPTION 'Cannot downgrade while code/lock evidence links exist';
                END IF;
            END $$;
        """)
        op.drop_constraint(
            "ck_muscle_validation_file_role",
            "muscle_parameter_validation_files",
            type_="check",
        )
        op.create_check_constraint(
            "ck_muscle_validation_file_role",
            "muscle_parameter_validation_files",
            "evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration')",
        )
