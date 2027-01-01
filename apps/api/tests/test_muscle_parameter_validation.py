"""肌肉参数验证证据登记测试；不把登记状态误当成科学验证通过。"""
import hashlib
import json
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
from app.ai.muscle_parameter_analysis_runs import (
    MuscleParameterAnalysisRunError, prepare_muscle_parameter_analysis_run,
)
from app.ai.muscle_parameter_validation_review import (
    MUSCLE_PARAMETER_VALIDATION_REVIEWER_SCOPE,
    MuscleParameterValidationReviewError,
    decide_muscle_parameter_validation,
    revoke_muscle_parameter_validation,
)
from app.models import (
    LifeRecord, MhrReviewerGrantRecord, MuscleExperimentalDataFileRecord, MuscleExperimentalDatasetRecord,
    MuscleParameterAnalysisRunRecord,
    MuscleExperimentProtocolRecord, MuscleParameterValidationAuditEventRecord,
    MuscleParameterValidationFileRecord, MuscleProfileRecord, UserRecord,
)


@pytest.fixture
def validation_context(tmp_path):
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    store = MuscleExperimentalDataFileStore(tmp_path / "objects")
    with factory() as db:
        db.add_all([
            UserRecord(user_id="owner", username="owner", password_hash="x", is_active=True),
            UserRecord(user_id="reviewer", username="reviewer", password_hash="x", is_active=True),
        ])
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


def _grant_reviewer(db, user_id="reviewer"):
    db.add(MhrReviewerGrantRecord(
        grant_id="grant-" + user_id,
        user_id=user_id,
        model_family=MUSCLE_PARAMETER_VALIDATION_REVIEWER_SCOPE,
        status="active",
        granted_by="owner" if user_id != "owner" else "reviewer",
        grant_reason="独立肌肉参数验证证据审核权限",
        created_at=datetime(2027, 1, 2, tzinfo=timezone.utc),
    ))
    db.flush()


def _review(ctx, *, decision="passed_for_scope", reviewer_id="reviewer"):
    db, store, dataset_id, protocol_id, muscle_id, *_ = ctx
    validation = _register(ctx)
    dataset = db.get(MuscleExperimentalDatasetRecord, dataset_id)
    protocol = db.get(MuscleExperimentProtocolRecord, protocol_id)
    dataset.status = "available"
    protocol.status = "reviewed"
    _grant_reviewer(db, reviewer_id)
    record, event = decide_muscle_parameter_validation(
        db,
        entity_id="life",
        validation_id=validation.validation_id,
        reviewer_user_id=reviewer_id,
        decision=decision,
        reason="独立复核证据完整性、实验范围与预先声明的验收阈值。",
        reviewer_attestation=("我已独立检查本次固定参数快照、原始输入、分析代码、依赖锁文件、实验协议、统计摘要、不确定度与适用范围；" * 3),
        store=store,
        now=datetime(2027, 1, 2, tzinfo=timezone.utc),
    )
    return record, event


def test_independent_review_passes_only_after_full_evidence_recheck(validation_context):
    ctx = validation_context
    record, event = _review(ctx)
    ctx[0].commit()
    assert record.status == "passed_for_scope"
    assert record.reviewer_user_id == "reviewer"
    assert event.event_type == "decision"
    assert event.from_status == "not_evaluated"
    assert event.evidence_manifest_sha256
    assert event.details_json["review_scope"] == "independent_human_evidence_review_only"
    assert event.details_json["scientific_validation_claim"] is False
    assert ctx[0].query(MuscleParameterValidationAuditEventRecord).filter_by(
        validation_id=record.validation_id,
    ).count() == 1


def test_independent_review_rejects_self_review(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    _grant_reviewer(ctx[0], "owner")
    with pytest.raises(MuscleParameterValidationReviewError, match="不能审批自己的映射|不能审核自己的"):
        decide_muscle_parameter_validation(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            reviewer_user_id="owner", decision="failed",
            reason="自审不得通过此操作执行。",
            reviewer_attestation="我已独立检查本次验证证据包及相关实验记录。" * 5,
            store=ctx[1],
        )


def test_independent_review_rejects_missing_reviewer_grant(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    with pytest.raises(MuscleParameterValidationReviewError, match="有效且匹配"):
        decide_muscle_parameter_validation(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            reviewer_user_id="reviewer", decision="failed",
            reason="当前缺少审核员专用授权。",
            reviewer_attestation="我已检查本次验证证据包，但当前账户没有对应审核授权。" * 4,
            store=ctx[1],
        )


def test_independent_review_rejects_parameter_snapshot_drift(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    profile = ctx[0].get(MuscleProfileRecord, ctx[4])
    profile.max_isometric_force_n = 150
    ctx[0].flush()
    _grant_reviewer(ctx[0])
    with pytest.raises(MuscleParameterValidationReviewError, match="参数快照"):
        decide_muscle_parameter_validation(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            reviewer_user_id="reviewer", decision="failed",
            reason="检查发现参数快照已经发生变化。",
            reviewer_attestation="我已检查验证记录的参数快照与当前肌肉配置，发现二者不一致。" * 4,
            store=ctx[1],
        )


def test_independent_review_rejects_tampered_evidence_bytes(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    raw_record = ctx[0].query(MuscleExperimentalDataFileRecord).filter_by(
        original_filename="raw.csv",
    ).one()
    object_path = ctx[1].root / raw_record.storage_key
    object_path.write_bytes(b"tampered")
    _grant_reviewer(ctx[0])
    with pytest.raises(MuscleParameterValidationReviewError, match="回读校验失败"):
        decide_muscle_parameter_validation(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            reviewer_user_id="reviewer", decision="failed",
            reason="检查发现原始输入证据内容已损坏。",
            reviewer_attestation="我已复核原始数据文件并发现其实际字节与登记摘要不一致。" * 4,
            store=ctx[1],
        )


def test_pass_requires_available_dataset_and_reviewed_protocol(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    _grant_reviewer(ctx[0])
    with pytest.raises(MuscleParameterValidationReviewError, match="已发布可用"):
        decide_muscle_parameter_validation(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            reviewer_user_id="reviewer", decision="passed_for_scope",
            reason="数据集和实验协议尚未达到通过条件。",
            reviewer_attestation="我已复核数据集与实验协议的状态，二者尚未满足通过条件。" * 4,
            store=ctx[1],
        )


def test_independent_reviewer_can_revoke_with_append_only_audit(validation_context):
    ctx = validation_context
    record, _ = _review(ctx)
    ctx[0].commit()
    raw_record = ctx[0].query(MuscleExperimentalDataFileRecord).filter_by(
        original_filename="raw.csv",
    ).one()
    (ctx[1].root / raw_record.storage_key).write_bytes(b"corrupted-after-approval")
    revoked, event = revoke_muscle_parameter_validation(
        ctx[0], entity_id="life", validation_id=record.validation_id,
        reviewer_user_id="reviewer", reason="复核后发现当前证据不再足以支持原有适用范围。",
        now=datetime(2027, 1, 3, tzinfo=timezone.utc),
    )
    ctx[0].commit()
    assert revoked.status == "revoked"
    assert event.event_type == "revoked"
    assert event.from_status == "passed_for_scope"
    assert event.to_status == "revoked"
    assert event.details_json["evidence_recheck_performed"] is False
    assert ctx[0].query(MuscleParameterValidationAuditEventRecord).filter_by(
        validation_id=record.validation_id,
    ).count() == 2
    with pytest.raises(MuscleParameterValidationReviewError, match="不能撤销"):
        revoke_muscle_parameter_validation(
            ctx[0], entity_id="life", validation_id=record.validation_id,
            reviewer_user_id="reviewer", reason="重复撤销不允许再次写入。",
        )


def test_prepare_analysis_run_persists_canonical_immutable_input_manifest(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    run = prepare_muscle_parameter_analysis_run(
        ctx[0], entity_id="life", validation_id=validation.validation_id,
        owner_user_id="owner", store=ctx[1],
        now=datetime(2027, 1, 4, tzinfo=timezone.utc),
    )
    ctx[0].commit()
    assert run.status == "prepared"
    assert run.manifest_schema_version == "muscle-analysis-input-manifest-v1"
    assert hashlib.sha256(
        json.dumps(
            run.input_manifest_json, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    ).hexdigest() == run.input_manifest_sha256
    assert run.input_manifest_json["analysis_code_commit"] == ctx[8]
    assert run.input_manifest_json["dependency_lock_sha256"] == ctx[9]
    roles = {item["evidence_role"] for item in run.input_manifest_json["files"]}
    assert {"raw_input", "analysis_code", "dependency_lock"}.issubset(roles)
    assert "statistics" not in run.input_manifest_json
    assert ctx[0].get(MuscleParameterAnalysisRunRecord, run.run_id) is not None


def test_prepare_analysis_run_rejects_corrupted_source_bytes(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    raw_record = ctx[0].get(MuscleExperimentalDataFileRecord, ctx[5])
    (ctx[1].root / raw_record.storage_key).write_bytes(b"changed-after-registration")
    with pytest.raises(MuscleParameterAnalysisRunError, match="回读校验失败"):
        prepare_muscle_parameter_analysis_run(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            owner_user_id="owner", store=ctx[1],
        )


def test_prepare_analysis_run_rejects_parameter_snapshot_drift(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    profile = ctx[0].get(MuscleProfileRecord, ctx[4])
    profile.max_isometric_force_n = 999
    ctx[0].flush()
    with pytest.raises(MuscleParameterAnalysisRunError, match="参数快照"):
        prepare_muscle_parameter_analysis_run(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            owner_user_id="owner", store=ctx[1],
        )


def test_prepare_analysis_run_rejects_revoked_validation(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    validation.status = "revoked"
    ctx[0].flush()
    with pytest.raises(MuscleParameterAnalysisRunError, match="撤销或已被替代"):
        prepare_muscle_parameter_analysis_run(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            owner_user_id="owner", store=ctx[1],
        )


def test_prepare_analysis_run_rejects_wrong_owner(validation_context):
    ctx = validation_context
    validation = _register(ctx)
    with pytest.raises(MuscleParameterAnalysisRunError, match="Life 不存在或不属于"):
        prepare_muscle_parameter_analysis_run(
            ctx[0], entity_id="life", validation_id=validation.validation_id,
            owner_user_id="reviewer", store=ctx[1],
        )
