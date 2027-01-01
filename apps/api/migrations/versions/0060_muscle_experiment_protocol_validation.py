"""建立肌肉实验协议、参数验证和验证文件关联记录。"""
from alembic import op
import sqlalchemy as sa

revision = "0060_muscle_experiment_protocol_validation"
down_revision = "0059_muscle_experimental_dataset_registry"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "muscle_experiment_protocols",
        sa.Column("protocol_id", sa.String(36), primary_key=True),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("pseudonymous_subject_code", sa.String(128), nullable=False),
        sa.Column("target_muscle", sa.String(128), nullable=False),
        sa.Column("task_type", sa.String(128), nullable=False),
        sa.Column("measurement_kind", sa.String(24), nullable=False),
        sa.Column("device_name", sa.String(255), nullable=False),
        sa.Column("device_configuration_json", sa.JSON(), nullable=False),
        sa.Column("calibration_file_id", sa.String(36), sa.ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("sampling_rate_hz", sa.Float(), nullable=True),
        sa.Column("posture_description", sa.Text(), nullable=True),
        sa.Column("joint_angles_json", sa.JSON(), nullable=False),
        sa.Column("external_load_value", sa.Float(), nullable=True),
        sa.Column("external_load_unit", sa.String(64), nullable=True),
        sa.Column("mvc_percent", sa.Float(), nullable=True),
        sa.Column("time_sync_method", sa.String(255), nullable=True),
        sa.Column("units_json", sa.JSON(), nullable=False),
        sa.Column("processing_steps_json", sa.JSON(), nullable=False),
        sa.Column("missing_data_json", sa.JSON(), nullable=False),
        sa.Column("exclusion_criteria", sa.Text(), nullable=True),
        sa.Column("measurement_uncertainty_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("measurement_kind IN ('direct_measurement', 'researcher_estimate', 'model_derived')", name="ck_muscle_protocol_measurement_kind"),
        sa.CheckConstraint("status IN ('draft', 'reviewed', 'restricted', 'withdrawn')", name="ck_muscle_protocol_status"),
        sa.CheckConstraint("sampling_rate_hz IS NULL OR sampling_rate_hz > 0", name="ck_muscle_protocol_sampling_rate"),
        sa.CheckConstraint("mvc_percent IS NULL OR (mvc_percent >= 0 AND mvc_percent <= 100)", name="ck_muscle_protocol_mvc_percent"),
    )
    op.create_index("ix_muscle_protocol_dataset_muscle", "muscle_experiment_protocols", ["dataset_id", "target_muscle"])
    op.create_index("ix_muscle_protocol_entity_status", "muscle_experiment_protocols", ["entity_id", "status"])

    op.create_table(
        "muscle_parameter_validations",
        sa.Column("validation_id", sa.String(36), primary_key=True),
        sa.Column("entity_id", sa.String(36), sa.ForeignKey("lives.entity_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("muscle_experimental_datasets.dataset_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("protocol_id", sa.String(36), sa.ForeignKey("muscle_experiment_protocols.protocol_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("muscle_id", sa.String(128), nullable=False),
        sa.Column("parameter_snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("analysis_code_commit", sa.String(64), nullable=False),
        sa.Column("dependency_lock_sha256", sa.String(64), nullable=False),
        sa.Column("split_rule_json", sa.JSON(), nullable=False),
        sa.Column("target_metrics_json", sa.JSON(), nullable=False),
        sa.Column("statistics_json", sa.JSON(), nullable=False),
        sa.Column("uncertainty_json", sa.JSON(), nullable=False),
        sa.Column("acceptance_thresholds_json", sa.JSON(), nullable=False),
        sa.Column("scope_json", sa.JSON(), nullable=False),
        sa.Column("validator_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reviewer_user_id", sa.String(36), sa.ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(parameter_snapshot_sha256) = 64", name="ck_muscle_validation_parameter_sha256"),
        sa.CheckConstraint("length(dependency_lock_sha256) = 64", name="ck_muscle_validation_dependency_sha256"),
        sa.CheckConstraint("status IN ('not_evaluated', 'insufficient_data', 'passed_for_scope', 'failed', 'superseded', 'revoked')", name="ck_muscle_validation_status"),
        sa.CheckConstraint("reviewer_user_id IS NULL OR reviewer_user_id <> validator_user_id", name="ck_muscle_validation_independent_reviewer"),
    )
    op.create_index("ix_muscle_validation_entity_status", "muscle_parameter_validations", ["entity_id", "status"])
    op.create_index("ix_muscle_validation_muscle_snapshot", "muscle_parameter_validations", ["muscle_id", "parameter_snapshot_sha256"])
    op.create_index("ix_muscle_validation_dataset_protocol", "muscle_parameter_validations", ["dataset_id", "protocol_id"])

    op.create_table(
        "muscle_parameter_validation_files",
        sa.Column("validation_id", sa.String(36), sa.ForeignKey("muscle_parameter_validations.validation_id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("file_id", sa.String(36), sa.ForeignKey("muscle_experimental_data_files.file_id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("evidence_role", sa.String(24), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("evidence_role IN ('raw_input', 'processed_input', 'protocol', 'calibration')", name="ck_muscle_validation_file_role"),
    )
    op.create_index("ix_muscle_validation_files_file", "muscle_parameter_validation_files", ["file_id"])

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_muscle_protocol_no_delete
            BEFORE DELETE ON muscle_experiment_protocols
            BEGIN SELECT RAISE(ABORT, 'Muscle experiment protocols cannot be deleted'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_protocol_identity_immutable
            BEFORE UPDATE OF entity_id, dataset_id, created_by_user_id, pseudonymous_subject_code,
                target_muscle, task_type, measurement_kind, device_name, device_configuration_json,
                calibration_file_id, sampling_rate_hz, posture_description, joint_angles_json,
                external_load_value, external_load_unit, mvc_percent, time_sync_method, units_json,
                processing_steps_json, missing_data_json, exclusion_criteria,
                measurement_uncertainty_json, created_at
            ON muscle_experiment_protocols
            BEGIN SELECT RAISE(ABORT, 'Muscle experiment protocol identity is immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_protocol_status_transition
            BEFORE UPDATE OF status ON muscle_experiment_protocols
            WHEN NOT (
                OLD.status = NEW.status
                OR (OLD.status = 'draft' AND NEW.status IN ('reviewed', 'restricted', 'withdrawn'))
                OR (OLD.status = 'reviewed' AND NEW.status IN ('restricted', 'withdrawn'))
                OR (OLD.status = 'restricted' AND NEW.status = 'withdrawn')
            )
            BEGIN SELECT RAISE(ABORT, 'Invalid muscle experiment protocol status transition'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_no_delete
            BEFORE DELETE ON muscle_parameter_validations
            BEGIN SELECT RAISE(ABORT, 'Muscle parameter validation records cannot be deleted'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_identity_immutable
            BEFORE UPDATE OF entity_id, dataset_id, protocol_id, muscle_id, parameter_snapshot_sha256,
                analysis_code_commit, dependency_lock_sha256, split_rule_json, target_metrics_json,
                statistics_json, uncertainty_json, acceptance_thresholds_json, scope_json,
                validator_user_id, created_at
            ON muscle_parameter_validations
            BEGIN SELECT RAISE(ABORT, 'Muscle parameter validation evidence is immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_reviewer_immutable
            BEFORE UPDATE OF reviewer_user_id ON muscle_parameter_validations
            WHEN OLD.reviewer_user_id IS NOT NULL AND NEW.reviewer_user_id IS NOT OLD.reviewer_user_id
            BEGIN SELECT RAISE(ABORT, 'Muscle validation reviewer identity is immutable once assigned'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_status_transition
            BEFORE UPDATE OF status ON muscle_parameter_validations
            WHEN NOT (
                OLD.status = NEW.status
                OR (OLD.status = 'not_evaluated' AND NEW.status IN ('insufficient_data', 'passed_for_scope', 'failed'))
                OR (OLD.status NOT IN ('superseded', 'revoked') AND NEW.status IN ('superseded', 'revoked'))
            )
            BEGIN SELECT RAISE(ABORT, 'Invalid muscle parameter validation status transition'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_decision_requires_reviewer
            BEFORE UPDATE OF status ON muscle_parameter_validations
            WHEN OLD.status = 'not_evaluated'
                AND NEW.status IN ('insufficient_data', 'passed_for_scope', 'failed')
                AND (
                    NEW.reviewer_user_id IS NULL
                    OR NEW.reviewed_at IS NULL
                    OR length(trim(coalesce(NEW.decision_reason, ''))) = 0
                )
            BEGIN SELECT RAISE(ABORT, 'Muscle validation decision requires an independent reviewer and reason'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_files_no_update
            BEFORE UPDATE ON muscle_parameter_validation_files
            BEGIN SELECT RAISE(ABORT, 'Muscle validation file links are immutable'); END
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_files_no_delete
            BEFORE DELETE ON muscle_parameter_validation_files
            BEGIN SELECT RAISE(ABORT, 'Muscle validation file links cannot be deleted'); END
        """)
    elif dialect == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_muscle_protocol_delete()
            RETURNS trigger AS $mval$
            BEGIN RAISE EXCEPTION 'Muscle experiment protocols cannot be deleted'; END;
            $mval$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_protocol_no_delete
            BEFORE DELETE ON muscle_experiment_protocols
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_protocol_delete()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_protocol_identity_update()
            RETURNS trigger AS $mval$
            BEGIN
                IF ROW(NEW.entity_id, NEW.dataset_id, NEW.created_by_user_id, NEW.pseudonymous_subject_code,
                    NEW.target_muscle, NEW.task_type, NEW.measurement_kind, NEW.device_name,
                    NEW.device_configuration_json::text, NEW.calibration_file_id, NEW.sampling_rate_hz,
                    NEW.posture_description, NEW.joint_angles_json::text, NEW.external_load_value,
                    NEW.external_load_unit, NEW.mvc_percent, NEW.time_sync_method, NEW.units_json::text,
                    NEW.processing_steps_json::text, NEW.missing_data_json::text, NEW.exclusion_criteria,
                    NEW.measurement_uncertainty_json::text, NEW.created_at)
                   IS DISTINCT FROM
                   ROW(OLD.entity_id, OLD.dataset_id, OLD.created_by_user_id, OLD.pseudonymous_subject_code,
                    OLD.target_muscle, OLD.task_type, OLD.measurement_kind, OLD.device_name,
                    OLD.device_configuration_json::text, OLD.calibration_file_id, OLD.sampling_rate_hz,
                    OLD.posture_description, OLD.joint_angles_json::text, OLD.external_load_value,
                    OLD.external_load_unit, OLD.mvc_percent, OLD.time_sync_method, OLD.units_json::text,
                    OLD.processing_steps_json::text, OLD.missing_data_json::text, OLD.exclusion_criteria,
                    OLD.measurement_uncertainty_json::text, OLD.created_at)
                THEN RAISE EXCEPTION 'Muscle experiment protocol identity is immutable'; END IF;
                IF NOT (
                    OLD.status = NEW.status
                    OR (OLD.status = 'draft' AND NEW.status IN ('reviewed', 'restricted', 'withdrawn'))
                    OR (OLD.status = 'reviewed' AND NEW.status IN ('restricted', 'withdrawn'))
                    OR (OLD.status = 'restricted' AND NEW.status = 'withdrawn')
                ) THEN RAISE EXCEPTION 'Invalid muscle experiment protocol status transition'; END IF;
                RETURN NEW;
            END;
            $mval$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_protocol_identity_immutable
            BEFORE UPDATE ON muscle_experiment_protocols
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_protocol_identity_update()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_validation_delete()
            RETURNS trigger AS $mval$
            BEGIN RAISE EXCEPTION 'Muscle parameter validation records cannot be deleted'; END;
            $mval$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_no_delete
            BEFORE DELETE ON muscle_parameter_validations
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_validation_delete()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_validation_identity_update()
            RETURNS trigger AS $mval$
            BEGIN
                IF ROW(NEW.entity_id, NEW.dataset_id, NEW.protocol_id, NEW.muscle_id,
                    NEW.parameter_snapshot_sha256, NEW.analysis_code_commit, NEW.dependency_lock_sha256,
                    NEW.split_rule_json::text, NEW.target_metrics_json::text, NEW.statistics_json::text,
                    NEW.uncertainty_json::text, NEW.acceptance_thresholds_json::text, NEW.scope_json::text,
                    NEW.validator_user_id, NEW.created_at)
                   IS DISTINCT FROM
                   ROW(OLD.entity_id, OLD.dataset_id, OLD.protocol_id, OLD.muscle_id,
                    OLD.parameter_snapshot_sha256, OLD.analysis_code_commit, OLD.dependency_lock_sha256,
                    OLD.split_rule_json::text, OLD.target_metrics_json::text, OLD.statistics_json::text,
                    OLD.uncertainty_json::text, OLD.acceptance_thresholds_json::text, OLD.scope_json::text,
                    OLD.validator_user_id, OLD.created_at)
                THEN RAISE EXCEPTION 'Muscle parameter validation evidence is immutable'; END IF;
                IF OLD.reviewer_user_id IS NOT NULL AND NEW.reviewer_user_id IS DISTINCT FROM OLD.reviewer_user_id THEN
                    RAISE EXCEPTION 'Muscle validation reviewer identity is immutable once assigned';
                END IF;
                IF NOT (
                    OLD.status = NEW.status
                    OR (OLD.status = 'not_evaluated' AND NEW.status IN ('insufficient_data', 'passed_for_scope', 'failed'))
                    OR (OLD.status NOT IN ('superseded', 'revoked') AND NEW.status IN ('superseded', 'revoked'))
                ) THEN RAISE EXCEPTION 'Invalid muscle parameter validation status transition'; END IF;
                IF OLD.status = 'not_evaluated'
                    AND NEW.status IN ('insufficient_data', 'passed_for_scope', 'failed')
                    AND (NEW.reviewer_user_id IS NULL OR NEW.reviewed_at IS NULL OR length(trim(coalesce(NEW.decision_reason, ''))) = 0)
                THEN RAISE EXCEPTION 'Muscle validation decision requires an independent reviewer and reason'; END IF;
                RETURN NEW;
            END;
            $mval$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_identity_immutable
            BEFORE UPDATE ON muscle_parameter_validations
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_validation_identity_update()
        """)
        op.execute("""
            CREATE FUNCTION reject_muscle_validation_file_link_mutation()
            RETURNS trigger AS $mval$
            BEGIN RAISE EXCEPTION 'Muscle validation file links are immutable'; END;
            $mval$ LANGUAGE plpgsql
        """)
        op.execute("""
            CREATE TRIGGER trg_muscle_validation_files_immutable
            BEFORE UPDATE OR DELETE ON muscle_parameter_validation_files
            FOR EACH ROW EXECUTE FUNCTION reject_muscle_validation_file_link_mutation()
        """)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for trigger in (
            "trg_muscle_protocol_no_delete", "trg_muscle_protocol_identity_immutable",
            "trg_muscle_protocol_status_transition",
            "trg_muscle_validation_no_delete", "trg_muscle_validation_identity_immutable",
            "trg_muscle_validation_reviewer_immutable",
            "trg_muscle_validation_status_transition", "trg_muscle_validation_decision_requires_reviewer",
            "trg_muscle_validation_files_no_update", "trg_muscle_validation_files_no_delete",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    elif dialect == "postgresql":
        for trigger, table in (
            ("trg_muscle_protocol_no_delete", "muscle_experiment_protocols"),
            ("trg_muscle_protocol_identity_immutable", "muscle_experiment_protocols"),
            ("trg_muscle_protocol_status_transition", "muscle_experiment_protocols"),
            ("trg_muscle_validation_no_delete", "muscle_parameter_validations"),
            ("trg_muscle_validation_identity_immutable", "muscle_parameter_validations"),
            ("trg_muscle_validation_files_immutable", "muscle_parameter_validation_files"),
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
        for function in (
            "reject_muscle_protocol_delete", "reject_muscle_protocol_identity_update",
            "reject_muscle_validation_delete", "reject_muscle_validation_identity_update",
            "reject_muscle_validation_file_link_mutation",
        ):
            op.execute(f"DROP FUNCTION IF EXISTS {function}()")
    op.drop_index("ix_muscle_validation_files_file", table_name="muscle_parameter_validation_files")
    op.drop_table("muscle_parameter_validation_files")
    op.drop_index("ix_muscle_validation_dataset_protocol", table_name="muscle_parameter_validations")
    op.drop_index("ix_muscle_validation_muscle_snapshot", table_name="muscle_parameter_validations")
    op.drop_index("ix_muscle_validation_entity_status", table_name="muscle_parameter_validations")
    op.drop_table("muscle_parameter_validations")
    op.drop_index("ix_muscle_protocol_entity_status", table_name="muscle_experiment_protocols")
    op.drop_index("ix_muscle_protocol_dataset_muscle", table_name="muscle_experiment_protocols")
    op.drop_table("muscle_experiment_protocols")
