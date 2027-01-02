"""肌肉实验协议登记与读取服务。"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MuscleExperimentalDataFileRecord,
    MuscleExperimentalDatasetRecord,
    MuscleExperimentProtocolRecord,
)

MAX_PROTOCOL_JSON_BYTES = 64 * 1024
_SUBJECT_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MEASUREMENT_KINDS = {"direct_measurement", "researcher_estimate", "model_derived"}


class MuscleExperimentProtocolError(ValueError):
    """实验协议内容、来源或权限边界无效。"""


def _bounded_json(value, field: str, expected_type, *, maximum=MAX_PROTOCOL_JSON_BYTES):
    if not isinstance(value, expected_type):
        raise MuscleExperimentProtocolError(f"{field}类型无效")
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise MuscleExperimentProtocolError(f"{field}必须是有限且可序列化的 JSON") from exc
    if len(encoded) > maximum:
        raise MuscleExperimentProtocolError(f"{field}超过 {maximum} 字节限制")
    return json.loads(encoded)


def _optional_text(value: str | None, field: str, maximum: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise MuscleExperimentProtocolError(f"{field}必须是文本")
    value = value.strip()
    if not value:
        return None
    if len(value) > maximum or any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise MuscleExperimentProtocolError(f"{field}长度或字符无效")
    return value


def _finite_number(value, field: str, *, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MuscleExperimentProtocolError(f"{field}必须是有限数值")
    number = float(value)
    if not math.isfinite(number):
        raise MuscleExperimentProtocolError(f"{field}必须是有限数值")
    if minimum is not None and number < minimum:
        raise MuscleExperimentProtocolError(f"{field}低于允许范围")
    if maximum is not None and number > maximum:
        raise MuscleExperimentProtocolError(f"{field}超过允许范围")
    return number


def create_experiment_protocol(
    db: Session,
    *,
    entity_id: str,
    dataset_id: str,
    owner_user_id: str,
    pseudonymous_subject_code: str,
    target_muscle: str,
    task_type: str,
    measurement_kind: str,
    device_name: str,
    device_configuration: dict,
    calibration_file_id: str | None = None,
    sampling_rate_hz: float | None = None,
    posture_description: str | None = None,
    joint_angles: dict,
    external_load_value: float | None = None,
    external_load_unit: str | None = None,
    mvc_percent: float | None = None,
    time_sync_method: str | None = None,
    units: dict,
    processing_steps: list,
    missing_data: dict,
    exclusion_criteria: str | None = None,
    measurement_uncertainty: dict,
    now: datetime | None = None,
) -> MuscleExperimentProtocolRecord:
    dataset = db.scalar(
        select(MuscleExperimentalDatasetRecord)
        .where(
            MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
            MuscleExperimentalDatasetRecord.entity_id == entity_id,
            MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        )
        .with_for_update()
    )
    if dataset is None:
        raise MuscleExperimentProtocolError("实验数据集不存在或不属于当前 Life")
    if dataset.status in {"restricted", "withdrawn"}:
        raise MuscleExperimentProtocolError("受限或已撤回的数据集不可新增实验协议")

    if not isinstance(pseudonymous_subject_code, str) or not _SUBJECT_CODE.fullmatch(pseudonymous_subject_code):
        raise MuscleExperimentProtocolError("受试者编号必须是不含姓名、邮箱或电话号码的匿名研究代码")
    if not isinstance(target_muscle, str) or target_muscle not in dataset.target_muscles:
        raise MuscleExperimentProtocolError("目标肌肉必须属于数据集登记的目标肌肉清单")
    if not isinstance(task_type, str) or not task_type.strip() or len(task_type.strip()) > 128:
        raise MuscleExperimentProtocolError("任务类型无效")
    task_type = task_type.strip()
    if not isinstance(measurement_kind, str) or measurement_kind not in _MEASUREMENT_KINDS:
        raise MuscleExperimentProtocolError("测量来源类型无效")
    if not isinstance(device_name, str) or not device_name.strip() or len(device_name.strip()) > 255:
        raise MuscleExperimentProtocolError("设备名称无效")
    device_name = device_name.strip()

    device_configuration_value = _bounded_json(device_configuration, "设备配置", dict)
    joint_angles_value = _bounded_json(joint_angles, "关节角度", dict)
    units_value = _bounded_json(units, "测量单位", dict)
    processing_steps_value = _bounded_json(processing_steps, "处理步骤", list)
    missing_data_value = _bounded_json(missing_data, "缺失数据说明", dict)
    uncertainty_value = _bounded_json(measurement_uncertainty, "测量不确定度", dict)
    if not joint_angles_value:
        raise MuscleExperimentProtocolError("至少需要一项关节角度")
    for joint, angle in joint_angles_value.items():
        if not isinstance(joint, str) or not joint or len(joint) > 128:
            raise MuscleExperimentProtocolError("关节角度键名无效")
        joint_angles_value[joint] = _finite_number(angle, f"关节角度 {joint}")
    if not units_value or any(
        not isinstance(key, str) or not key or not isinstance(unit, str) or not unit.strip() or len(unit) > 64
        for key, unit in units_value.items()
    ):
        raise MuscleExperimentProtocolError("单位映射必须包含有效的变量名与单位")
    if len(processing_steps_value) > 64 or any(not isinstance(step, dict) for step in processing_steps_value):
        raise MuscleExperimentProtocolError("处理步骤最多 64 项，且每项必须是 JSON 对象")

    if sampling_rate_hz is not None:
        sampling_rate_hz = _finite_number(sampling_rate_hz, "采样率", minimum=0.000001, maximum=1_000_000)
    if mvc_percent is not None:
        mvc_percent = _finite_number(mvc_percent, "MVC 百分比", minimum=0, maximum=100)
    if external_load_value is not None:
        external_load_value = _finite_number(external_load_value, "外部负荷", minimum=0)
    if external_load_unit is not None:
        external_load_unit = _optional_text(external_load_unit, "外部负荷单位", 64)
        if external_load_value is None and external_load_unit is not None:
            raise MuscleExperimentProtocolError("未提供外部负荷数值时不得单独提供负荷单位")
    if external_load_value is not None and not external_load_unit:
        raise MuscleExperimentProtocolError("提供外部负荷数值时必须提供单位")
    posture_description = _optional_text(posture_description, "姿势描述", 4000)
    exclusion_criteria = _optional_text(exclusion_criteria, "排除标准", 4000)
    time_sync_method = _optional_text(time_sync_method, "时间同步方法", 255)

    if calibration_file_id is not None:
        calibration = db.scalar(select(MuscleExperimentalDataFileRecord).where(
            MuscleExperimentalDataFileRecord.file_id == calibration_file_id,
            MuscleExperimentalDataFileRecord.dataset_id == dataset_id,
            MuscleExperimentalDataFileRecord.file_role == "calibration",
            MuscleExperimentalDataFileRecord.status == "active",
        ))
        if calibration is None:
            raise MuscleExperimentProtocolError("校准文件必须是同一数据集中的活动 calibration 文件")

    record = MuscleExperimentProtocolRecord(
        protocol_id=str(uuid4()),
        entity_id=entity_id,
        dataset_id=dataset_id,
        created_by_user_id=owner_user_id,
        pseudonymous_subject_code=pseudonymous_subject_code,
        target_muscle=target_muscle,
        task_type=task_type,
        measurement_kind=measurement_kind,
        device_name=device_name,
        device_configuration_json=device_configuration_value,
        calibration_file_id=calibration_file_id,
        sampling_rate_hz=sampling_rate_hz,
        posture_description=posture_description,
        joint_angles_json=joint_angles_value,
        external_load_value=external_load_value,
        external_load_unit=external_load_unit,
        mvc_percent=mvc_percent,
        time_sync_method=time_sync_method,
        units_json=units_value,
        processing_steps_json=processing_steps_value,
        missing_data_json=missing_data_value,
        exclusion_criteria=exclusion_criteria,
        measurement_uncertainty_json=uncertainty_value,
        status="draft",
        created_at=now or datetime.now(timezone.utc),
    )
    db.add(record)
    db.flush()
    return record


def list_owned_experiment_protocols(
    db: Session, *, entity_id: str, dataset_id: str, owner_user_id: str,
) -> list[MuscleExperimentProtocolRecord]:
    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
        MuscleExperimentalDatasetRecord.entity_id == entity_id,
        MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        MuscleExperimentalDatasetRecord.status.in_({"draft", "source_reviewed", "available"}),
    ))
    if dataset is None:
        raise MuscleExperimentProtocolError("实验数据集不存在、不属于当前 Life 或当前状态不可读取")
    return list(db.scalars(
        select(MuscleExperimentProtocolRecord)
        .where(
            MuscleExperimentProtocolRecord.entity_id == entity_id,
            MuscleExperimentProtocolRecord.dataset_id == dataset_id,
        )
        .order_by(MuscleExperimentProtocolRecord.created_at.desc())
    ).all())
