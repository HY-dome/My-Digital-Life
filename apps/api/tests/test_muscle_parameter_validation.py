"""肌肉参数验证证据登记测试；不把登记状态误当成科学验证通过。"""
import hashlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.ai.muscle_experimental_dataset import register_experimental_dataset
from app.ai.muscle_experimental_data_files import (
    MuscleExperimentalDataFileStore, register_experimental_data_file,
)
from app.ai.muscle_experiment_protocols import create_experiment_protocol
from app.ai.muscle_parameter_validation import (
    MuscleParameterValidationError, create_muscle_parameter_validation,
    list_owned_muscle_parameter_validations,
)
from app.models import (
    LifeRecord, MuscleExperimentalDatasetRecord, MuscleExperimentProtocolRecord, MuscleParameterValidationFileRecord, MuscleProfileRecord, UserRecord,
)


@pytest.fixture
def validation_context(tmp_path):
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    store = MuscleExperimentalDataFileStore(tmp_path / "objects")
    with factory() as db:
        db.add(UserRecord(user_id="owner", username="owner", password_hash="x", is_active=True))
        db.flush()
        db.add(LifeRecord(entity_id="life", owner_user_id="owner"))
        db.flush()
        dataset = register_experimental_dataset(
            db, entity_id="life", owner_user_id="owner",
            source_title="Open biomechanics dataset", source_authors=["Research Group"],
            source_url="https://example.org/dataset", source_version="1",
            license_identifier="CC-BY-4.0", dataset_scope="Adult participants",
            target_muscles=["vastus_lateralis"], measurement_modalities=["surface_emg"],
            source_manifest={"files": []},
        )
        protocol = create_experiment_protocol(
            db, entity_id="life", dataset_id=dataset.dataset_id, owner_user_id="owner",
            pseudonymous_subject_code="SUBJ-001", target_muscle="vastus_lateralis",
            task_type="isometric_knee_extension", measurement_kind="direct_measurement",
            device_name="EMG", device_configuration={"channels": 8},
            joint_angles={"knee_flexion": 30}, units={"emg": "mV"},
            processing_steps=[{"step": "bandpass"}], missing_data={"strategy": "none"},
            measurement_uncertainty={"standard_error_mV": 0.02},
        )
        profile = MuscleProfileRecord(
            muscle_id="muscle-1", rig_id="rig-1", entity_id="life",
            name="vastus_lateralis", origin_joint="hip", insertion_joint="knee",
            target_joint="knee", torque_axis_xyz=[1, 0, 0],
            origin_offset_m=[0, 0, 0], insertion_offset_m=[0, 0, 0],
            via_points=[], joint_contributions=[], max_isometric_force_n=100,
            optimal_fiber_length_m=0.12, tendon_slack_length_m=0.2,
            pennation_angle_rad=0.1, moment_arm_m=0.04,
            moment_arm_mode="fixed", activation_tau_s=0.03,
            parameter_source_type="literature", parameter_source_name="Study",
            parameter_source_version="1", parameter_source_locator="doi:10.1234/test",
            parameter_source_license="CC-BY-4.0", parameter_source_sha256="a" * 64,
        )
        db.add(profile)
        db.flush()

        commit = "b" * 40
        raw = register_experimental_data_file(
            db, store, dataset_id=dataset.dataset_id, uploader_user_id="owner",
            original_filename="raw.csv", file_role="raw_measurement", content=b"raw-data",
        )
        code = register_experimental_data_file(
            db, store, dataset_id=dataset.dataset_id, uploader_user_id="owner",
            original_filename="analysis.py", file_role="analysis_code",
            content=b"print('analysis')", processing_code_commit=commit,
        )
        lock_bytes = b"locked-dependencies"
        lock = register_experimental_data_file(
            db, store, dataset_id=dataset.dataset_id, uploader_user_id="owner",
            original_filename="requirements.lock", file_role="metadata", content=lock_bytes,
        )
        db.commit()
        yield db, store, dataset.dataset_id, protocol.protocol_id, profile.muscle_id, raw.file_id, code.file_id, lock.file_id, commit, hashlib.sha256(lock_bytes).hexdigest()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _register(ctx, **overrides):
    db, store, dataset_id, protocol_id, muscle_id, raw_id, code_id, lock_id, commit, lock_sha = ctx
    values = dict(
        entity_id="life", dataset_id=dataset_id, protocol_id=protocol_id,
        muscle_id=muscle_id, owner_user_id="owner", store=store,
        analysis_code_commit=commit, dependency_lock_sha256=lock_sha,
        split_rule={"method": "subject_grouped", "grouping_key": "pseudonymous_subject_code"},
        target_metrics={"torque_rmse_nm": 0.12},
        statistics={"sample_count": 12, "mean_nm": 24.5},
        uncertainty={"confidence_interval_95": [22.1, 26.9]},
        acceptance_thresholds={"torque_rmse_nm_max": 0.2},
        scope={"task": "isometric_knee_extension", "population": "adult participants"},
        evidence_files=[
            {"file_id": raw_id, "evidence_role": "raw_input"},
            {"file_id": code_id, "evidence_role": "analysis_code"},
            {"file_id": lock_id, "evidence_role": "dependency_lock"},
        ],
        now=datetime(2027, 1, 2, tzinfo=timezone.utc),
    )
    values.update(overrides)
    return create_muscle_parameter_validation(db, **values)


def test_validation_registers_immutable_snapshot_and_verified_files(validation_context):
    ctx = validation_context
    record = _register(ctx)
    ctx[0].commit()
    assert record.status == "not_evaluated"
    assert record.parameter_snapshot_sha256
    assert record.validator_user_id == "owner"
    assert ctx[0].query(MuscleParameterValidationFileRecord).filter_by(validation_id=record.validation_id).count() == 3


@pytest.mark.parametrize("changes, message", [
    ({"analysis_code_commit": "bad"}, "Git commit"),
    ({"dependency_lock_sha256": "c" * 64}, "依赖锁文件摘要"),
    ({"split_rule": {"method": "random"}}, "随机划分"),
    ({"statistics": {"rmse": float("nan")}}, "无效或非有限 JSON"),
    ({"statistics": {"rmse": True}}, "不允许布尔值"),
    ({"split_rule": {"method": []}}, "划分方法"),
    ({"evidence_files": [{"file_id": "x", "evidence_role": []}]}, "标识或角色无效"),
    ({"evidence_files": []}, "1–128 项"),
])
def test_validation_rejects_incomplete_or_invalid_evidence(validation_context, changes, message):
    with pytest.raises(MuscleParameterValidationError, match=message):
        _register(validation_context, **changes)


def test_validation_rejects_wrong_muscle_or_missing_code_evidence(validation_context):
    with pytest.raises(MuscleParameterValidationError, match="肌肉参数配置"):
        _register(validation_context, muscle_id="not-this-muscle")
    ctx = validation_context
    with pytest.raises(MuscleParameterValidationError, match="缺少必需证据角色"):
        _register(ctx, evidence_files=[{"file_id": ctx[5], "evidence_role": "raw_input"}])


def test_validation_listing_hides_restricted_dataset_and_withdrawn_protocol(validation_context):
    ctx = validation_context
    record = _register(ctx)
    ctx[0].commit()
    visible = list_owned_muscle_parameter_validations(
        ctx[0], entity_id="life", owner_user_id="owner",
    )
    assert [item.validation_id for item in visible] == [record.validation_id]
    dataset = ctx[0].get(MuscleExperimentalDatasetRecord, ctx[2])
    dataset.status = "restricted"
    ctx[0].flush()
    assert list_owned_muscle_parameter_validations(
        ctx[0], entity_id="life", owner_user_id="owner",
    ) == []
    dataset.status = "available"
    protocol = ctx[0].get(MuscleExperimentProtocolRecord, ctx[3])
    protocol.status = "withdrawn"
    ctx[0].flush()
    assert list_owned_muscle_parameter_validations(
        ctx[0], entity_id="life", owner_user_id="owner",
    ) == []
