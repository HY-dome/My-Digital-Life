"""SQLite 迁移测试：实验协议、参数验证和证据关联不可篡改。"""
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


MIGRATION_PATH = (
    Path(__file__).parents[1] / "migrations" / "versions"
    / "0060_muscle_experiment_protocol_validation.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("muscle_experiment_protocol_validation", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _base_schema(connection):
    connection.execute(text("CREATE TABLE lives (entity_id TEXT PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE users (user_id TEXT PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE muscle_experimental_datasets (dataset_id TEXT PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE muscle_experimental_data_files (file_id TEXT PRIMARY KEY)"))
    connection.execute(text("INSERT INTO lives VALUES ('life-1')"))
    connection.execute(text("INSERT INTO users VALUES ('user-1'), ('user-2')"))
    connection.execute(text("INSERT INTO muscle_experimental_datasets VALUES ('dataset-1')"))
    connection.execute(text("INSERT INTO muscle_experimental_data_files VALUES ('file-1')"))


def test_sqlite_protocol_and_validation_evidence_are_immutable():
    engine = create_engine("sqlite://")
    migration = _load_migration()
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        _base_schema(connection)
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration.upgrade()

        connection.execute(text("""
            INSERT INTO muscle_experiment_protocols (
                protocol_id, entity_id, dataset_id, created_by_user_id, pseudonymous_subject_code,
                target_muscle, task_type, measurement_kind, device_name, device_configuration_json,
                sampling_rate_hz, joint_angles_json, units_json, processing_steps_json,
                missing_data_json, measurement_uncertainty_json, status, created_at
            ) VALUES (
                'protocol-1', 'life-1', 'dataset-1', 'user-1', 'subject-001',
                'vastus_lateralis', 'isometric_knee_extension', 'direct_measurement', 'ultrasound-A',
                '{}', 100.0, '{}', '{}', '[]', '{}', '{}', 'draft', CURRENT_TIMESTAMP
            )
        """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experiment_protocols SET target_muscle='tampered'
                WHERE protocol_id='protocol-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM muscle_experiment_protocols WHERE protocol_id='protocol-1'"))
        connection.execute(text("""
            UPDATE muscle_experiment_protocols SET status='reviewed'
            WHERE protocol_id='protocol-1'
        """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_experiment_protocols SET status='draft'
                WHERE protocol_id='protocol-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                INSERT INTO muscle_experiment_protocols (
                    protocol_id, entity_id, dataset_id, created_by_user_id, pseudonymous_subject_code,
                    target_muscle, task_type, measurement_kind, device_name, device_configuration_json,
                    sampling_rate_hz, joint_angles_json, units_json, processing_steps_json,
                    missing_data_json, measurement_uncertainty_json, status, created_at
                ) VALUES (
                    'bad-protocol', 'life-1', 'dataset-1', 'user-1', 'subject-002',
                    'tibialis_anterior', 'isometric', 'direct_measurement', 'device-B',
                    '{}', 0, '{}', '{}', '[]', '{}', '{}', 'draft', CURRENT_TIMESTAMP
                )
            """))

        connection.execute(text("""
            INSERT INTO muscle_parameter_validations (
                validation_id, entity_id, dataset_id, protocol_id, muscle_id,
                parameter_snapshot_sha256, analysis_code_commit, dependency_lock_sha256,
                split_rule_json, target_metrics_json, statistics_json, uncertainty_json,
                acceptance_thresholds_json, scope_json, validator_user_id, status, created_at
            ) VALUES (
                'validation-1', 'life-1', 'dataset-1', 'protocol-1', 'vastus_lateralis',
                :digest, 'aabbccdd', :digest, '{}', '{}', '{}', '{}', '{}', '{}',
                'user-1', 'not_evaluated', CURRENT_TIMESTAMP
            )
        """), {"digest": "a" * 64})
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_parameter_validations SET scope_json='{"scope":"broader"}'
                WHERE validation_id='validation-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM muscle_parameter_validations WHERE validation_id='validation-1'"))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_parameter_validations SET status='insufficient_data'
                WHERE validation_id='validation-1'
            """))
        connection.execute(text("""
            UPDATE muscle_parameter_validations
            SET reviewer_user_id='user-2', status='failed',
                decision_reason='Independent review completed', reviewed_at=CURRENT_TIMESTAMP
            WHERE validation_id='validation-1'
        """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_parameter_validations SET status='passed_for_scope'
                WHERE validation_id='validation-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_parameter_validations SET reviewer_user_id='user-1'
                WHERE validation_id='validation-1'
            """))

        connection.execute(text("""
            INSERT INTO muscle_parameter_validation_files
                (validation_id, file_id, evidence_role, created_at)
            VALUES ('validation-1', 'file-1', 'raw_input', CURRENT_TIMESTAMP)
        """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                UPDATE muscle_parameter_validation_files SET evidence_role='processed_input'
                WHERE validation_id='validation-1' AND file_id='file-1'
            """))
        with pytest.raises(IntegrityError):
            connection.execute(text("""
                DELETE FROM muscle_parameter_validation_files
                WHERE validation_id='validation-1' AND file_id='file-1'
            """))

        migration.downgrade()
    engine.dispose()


def test_postgresql_migration_declares_protocol_validation_guards():
    source = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "BEFORE UPDATE ON muscle_experiment_protocols" in source
    assert "BEFORE DELETE ON muscle_experiment_protocols" in source
    assert "BEFORE UPDATE ON muscle_parameter_validations" in source
    assert "BEFORE DELETE ON muscle_parameter_validations" in source
    assert "reviewer identity is immutable once assigned" in source
    assert "Invalid muscle experiment protocol status transition" in source
    assert "Invalid muscle parameter validation status transition" in source
    assert "decision requires an independent reviewer and reason" in source
    assert "BEFORE UPDATE OR DELETE ON muscle_parameter_validation_files" in source
    assert "NEW.device_configuration_json::text" in source
    assert "NEW.scope_json::text" in source
    assert "reviewer_user_id <> validator_user_id" in source
