"""肌肉参数验证证据登记；创建记录不等于验证通过。"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from .muscle_experimental_data_files import MuscleExperimentalDataFileStore, MuscleExperimentalDataFileError
from ..models import (
    LifeRecord,
    MuscleExperimentalDataFileRecord,
    MuscleExperimentalDatasetRecord,
    MuscleExperimentProtocolRecord,
    MuscleParameterValidationFileRecord,
    MuscleParameterValidationRecord,
    MuscleProfileRecord,
)
from .muscle_parameter_review import (
    muscle_parameter_evidence_sha256,
    muscle_parameter_evidence_snapshot,
)

_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_GIT_COMMIT = re.compile(r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
_MAX_JSON_BYTES = 64 * 1024
_FILE_ROLE_MAP = {
    "raw_input": "raw_measurement",
    "processed_input": "processed_derivative",
    "protocol": "protocol",
    "calibration": "calibration",
    "analysis_code": "analysis_code",
    "dependency_lock": "metadata",
}


class MuscleParameterValidationError(ValueError):
    """参数验证证据、实验关联或权限不满足要求。"""


def _json_object(value, field: str) -> dict:
    if not isinstance(value, dict):
        raise MuscleParameterValidationError(f"{field}必须是 JSON 对象")
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise MuscleParameterValidationError(f"{field}包含无效或非有限 JSON 值") from exc
    if len(raw) > _MAX_JSON_BYTES:
        raise MuscleParameterValidationError(f"{field}超过 64 KiB")
    return json.loads(raw)


def _require_nonempty(value: dict, field: str) -> dict:
    if not value:
        raise MuscleParameterValidationError(f"{field}不能为空")
    return value


def _validate_numeric_tree(value, field: str, *, depth: int = 0) -> None:
    if depth > 12:
        raise MuscleParameterValidationError(f"{field}嵌套层级过深")
    if isinstance(value, bool):
        raise MuscleParameterValidationError(f"{field}不允许布尔值充当数值")
    if value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            raise MuscleParameterValidationError(f"{field}必须是有限数值")
        return
    if isinstance(value, list):
        for item in value:
            _validate_numeric_tree(item, field, depth=depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise MuscleParameterValidationError(f"{field}键名无效")
            _validate_numeric_tree(item, field, depth=depth + 1)
        return
    raise MuscleParameterValidationError(f"{field}包含不支持的数据类型")


def create_muscle_parameter_validation(
    db: Session,
    *,
    entity_id: str,
    dataset_id: str,
    protocol_id: str,
    muscle_id: str,
    owner_user_id: str,
    analysis_code_commit: str,
    dependency_lock_sha256: str,
    split_rule: dict,
    target_metrics: dict,
    statistics: dict,
    uncertainty: dict,
    acceptance_thresholds: dict,
    scope: dict,
    evidence_files: list[dict],
    store: MuscleExperimentalDataFileStore,
    now: datetime | None = None,
) -> MuscleParameterValidationRecord:
    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
        LifeRecord.owner_user_id == owner_user_id,
    ).with_for_update())
    if life is None:
        raise MuscleParameterValidationError("Life 不存在或不属于当前所有者")

    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
        MuscleExperimentalDatasetRecord.entity_id == entity_id,
        MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        MuscleExperimentalDatasetRecord.status.in_({"draft", "source_reviewed", "available"}),
    ).with_for_update())
    if dataset is None:
        raise MuscleParameterValidationError("数据集不存在、不属于当前 Life 或当前状态不可用于验证")

    protocol = db.scalar(select(MuscleExperimentProtocolRecord).where(
        MuscleExperimentProtocolRecord.protocol_id == protocol_id,
        MuscleExperimentProtocolRecord.dataset_id == dataset_id,
        MuscleExperimentProtocolRecord.entity_id == entity_id,
        MuscleExperimentProtocolRecord.created_by_user_id == owner_user_id,
    ).with_for_update())
    if protocol is None or protocol.status in {"restricted", "withdrawn"}:
        raise MuscleParameterValidationError("实验协议不存在或已受限/撤回")
    if protocol.target_muscle not in dataset.target_muscles:
        raise MuscleParameterValidationError("实验协议目标肌肉不在数据集范围内")

    profile = db.scalar(select(MuscleProfileRecord).where(
        MuscleProfileRecord.muscle_id == muscle_id,
        MuscleProfileRecord.entity_id == entity_id,
    ).with_for_update())
    if profile is None:
        raise MuscleParameterValidationError("肌肉参数配置不存在或不属于当前 Life")
    if profile.name.casefold() != protocol.target_muscle.casefold():
        raise MuscleParameterValidationError("肌肉参数配置与实验协议目标肌肉不匹配")

    if not isinstance(analysis_code_commit, str) or not _GIT_COMMIT.fullmatch(analysis_code_commit):
        raise MuscleParameterValidationError("分析代码必须绑定完整 40/64 位 Git commit SHA")
    if not isinstance(dependency_lock_sha256, str) or not _SHA256.fullmatch(dependency_lock_sha256):
        raise MuscleParameterValidationError("依赖锁文件必须绑定有效 SHA-256")

    split_value = _require_nonempty(_json_object(split_rule, "数据集划分规则"), "数据集划分规则")
    metrics_value = _require_nonempty(_json_object(target_metrics, "目标指标"), "目标指标")
    stats_value = _require_nonempty(_json_object(statistics, "统计结果"), "统计结果")
    uncertainty_value = _require_nonempty(_json_object(uncertainty, "不确定度"), "不确定度")
    thresholds_value = _require_nonempty(_json_object(acceptance_thresholds, "验收阈值"), "验收阈值")
    scope_value = _require_nonempty(_json_object(scope, "适用范围"), "适用范围")
    for field, value in (
        ("目标指标", metrics_value), ("统计结果", stats_value),
        ("不确定度", uncertainty_value), ("验收阈值", thresholds_value),
    ):
        _validate_numeric_tree(value, field)

    split_method = split_value.get("method")
    grouping_key = split_value.get("grouping_key")
    if not isinstance(split_method, str) or split_method not in {"subject_grouped", "session_grouped", "temporal", "random"}:
        raise MuscleParameterValidationError("划分方法必须明确声明")
    if split_method in {"subject_grouped", "session_grouped"} and (
        not isinstance(grouping_key, str) or not grouping_key.strip()
    ):
        raise MuscleParameterValidationError("分组划分必须明确声明 grouping_key")
    if split_method == "random" and split_value.get("leakage_control") != "explicitly_reviewed":
        raise MuscleParameterValidationError("随机划分必须明确记录泄漏控制审查")

    if not isinstance(evidence_files, list) or not evidence_files or len(evidence_files) > 128:
        raise MuscleParameterValidationError("证据文件必须为 1–128 项")
    seen: set[tuple[str, str]] = set()
    required_roles = {"raw_input", "analysis_code", "dependency_lock"}
    present_roles: set[str] = set()
    linked_files: list[tuple[MuscleExperimentalDataFileRecord, str]] = []
    for item in evidence_files:
        if not isinstance(item, dict) or set(item) != {"file_id", "evidence_role"}:
            raise MuscleParameterValidationError("证据文件仅允许 file_id 与 evidence_role")
        file_id, role = item["file_id"], item["evidence_role"]
        if not isinstance(file_id, str) or not isinstance(role, str) or role not in _FILE_ROLE_MAP:
            raise MuscleParameterValidationError("证据文件标识或角色无效")
        if (file_id, role) in seen:
            raise MuscleParameterValidationError("证据文件关联不能重复")
        seen.add((file_id, role))
        file_record = db.scalar(select(MuscleExperimentalDataFileRecord).where(
            MuscleExperimentalDataFileRecord.file_id == file_id,
            MuscleExperimentalDataFileRecord.dataset_id == dataset_id,
            MuscleExperimentalDataFileRecord.status == "active",
        ))
        if file_record is None or file_record.file_role != _FILE_ROLE_MAP[role]:
            raise MuscleParameterValidationError(f"{role} 文件不存在、非活动状态或文件类型不匹配")
        if role == "analysis_code" and file_record.processing_code_commit != analysis_code_commit:
            raise MuscleParameterValidationError("分析代码文件的 Git commit 与登记的 commit 不一致")
        if role == "dependency_lock" and file_record.sha256 != dependency_lock_sha256:
            raise MuscleParameterValidationError("依赖锁文件摘要与登记的 SHA-256 不一致")
        try:
            store.read_verified(file_record.storage_key, file_record.sha256, file_record.byte_length)
        except MuscleExperimentalDataFileError as exc:
            raise MuscleParameterValidationError(f"{role} 证据文件内容校验失败") from exc
        present_roles.add(role)
        linked_files.append((file_record, role))
    missing = required_roles - present_roles
    if missing:
        raise MuscleParameterValidationError("缺少必需证据角色：" + ", ".join(sorted(missing)))

    snapshot = muscle_parameter_evidence_snapshot(profile)
    snapshot_sha256 = muscle_parameter_evidence_sha256(snapshot)
    record = MuscleParameterValidationRecord(
        validation_id=str(uuid4()),
        entity_id=entity_id,
        dataset_id=dataset_id,
        protocol_id=protocol_id,
        muscle_id=muscle_id,
        parameter_snapshot_sha256=snapshot_sha256,
        analysis_code_commit=analysis_code_commit,
        dependency_lock_sha256=dependency_lock_sha256,
        split_rule_json=split_value,
        target_metrics_json=metrics_value,
        statistics_json=stats_value,
        uncertainty_json=uncertainty_value,
        acceptance_thresholds_json=thresholds_value,
        scope_json=scope_value,
        validator_user_id=owner_user_id,
        status="not_evaluated",
        created_at=now or datetime.now(timezone.utc),
    )
    db.add(record)
    db.flush()
    for file_record, role in linked_files:
        db.add(MuscleParameterValidationFileRecord(
            validation_id=record.validation_id,
            file_id=file_record.file_id,
            evidence_role=role,
            created_at=now or datetime.now(timezone.utc),
        ))
    db.flush()
    return record


def list_owned_muscle_parameter_validations(
    db: Session, *, entity_id: str, owner_user_id: str,
) -> list[MuscleParameterValidationRecord]:
    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
        LifeRecord.owner_user_id == owner_user_id,
    ))
    if life is None:
        raise MuscleParameterValidationError("Life 不存在或不属于当前所有者")
    return list(db.scalars(
        select(MuscleParameterValidationRecord)
        .join(
            MuscleExperimentalDatasetRecord,
            MuscleExperimentalDatasetRecord.dataset_id == MuscleParameterValidationRecord.dataset_id,
        )
        .join(
            MuscleExperimentProtocolRecord,
            MuscleExperimentProtocolRecord.protocol_id == MuscleParameterValidationRecord.protocol_id,
        )
        .where(
            MuscleParameterValidationRecord.entity_id == entity_id,
            MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
            MuscleExperimentalDatasetRecord.status.in_({"draft", "source_reviewed", "available"}),
            MuscleExperimentProtocolRecord.created_by_user_id == owner_user_id,
            MuscleExperimentProtocolRecord.status.notin_({"restricted", "withdrawn"}),
        )
        .order_by(MuscleParameterValidationRecord.created_at.desc())
    ).all())
