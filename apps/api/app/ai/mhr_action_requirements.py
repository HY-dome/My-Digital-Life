"""MHR 服务端动作需求清单。

该清单由服务端代码版本控制，不读取客户端动作注册表或客户端自报的关节列表。
当前尚无经独立解剖/肌肉证据审核的动作条目，因此默认空清单，所有 MHR 执行继续拒绝。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


MHR_ACTION_REQUIREMENTS_VERSION = "mhr-action-requirements-v1"

# 只有完成专家审核、证据归档和独立复核后，才能在此添加条目。
# 不要根据关节近似名称、数组索引或客户端传入的 required_joint_names 自动生成。
MHR_ACTION_REQUIREMENTS: dict[str, dict[str, tuple[str, ...]]] = {}


class MhrActionRequirementError(ValueError):
    """动作没有可信需求定义，或需求覆盖不完整。"""


@dataclass(frozen=True)
class MhrActionRequirement:
    action_id: str
    version: str
    required_source_body_names: tuple[str, ...]
    required_muscle_names: tuple[str, ...]


def resolve_mhr_action_requirement(
    action_plan: Any,
    *,
    registry: Mapping[str, Mapping[str, tuple[str, ...]]] = MHR_ACTION_REQUIREMENTS,
) -> MhrActionRequirement:
    if not isinstance(action_plan, dict) or action_plan.get("schema") != "digital-life.body-action-plan.v1":
        raise MhrActionRequirementError("动作需求清单拒绝缺失或无效的服务端动作计划")
    action_id = action_plan.get("control")
    if not isinstance(action_id, str) or not action_id:
        raise MhrActionRequirementError("动作需求清单缺少服务端动作类型")
    raw = registry.get(action_id)
    if not isinstance(raw, Mapping):
        raise MhrActionRequirementError(
            f"动作需求清单 {MHR_ACTION_REQUIREMENTS_VERSION} 尚未配置动作：{action_id}"
        )
    source_bodies = raw.get("required_source_body_names")
    muscles = raw.get("required_muscle_names")
    for field, values in (
        ("required_source_body_names", source_bodies),
        ("required_muscle_names", muscles),
    ):
        if (
            not isinstance(values, tuple) or not values
            or any(not isinstance(value, str) or not value.strip() for value in values)
            or len(values) != len(set(values))
        ):
            raise MhrActionRequirementError(f"动作需求清单 {action_id}.{field} 必须是非空、唯一的服务端名称元组")
    return MhrActionRequirement(
        action_id=action_id,
        version=MHR_ACTION_REQUIREMENTS_VERSION,
        required_source_body_names=source_bodies,
        required_muscle_names=muscles,
    )


def verify_mhr_action_requirement_coverage(
    requirement: MhrActionRequirement,
    *,
    mapping_document: Any,
    action_plan: Any,
    muscle_profiles: Mapping[str, Any],
    rig_joint_names: set[str],
) -> None:
    if not isinstance(mapping_document, dict) or not isinstance(mapping_document.get("mappings"), list):
        raise MhrActionRequirementError("动作需求清单无法读取已批准的映射文档")
    mappings = mapping_document["mappings"]
    for source_name in requirement.required_source_body_names:
        matches = [
            item for item in mappings
            if isinstance(item, dict) and item.get("sourceBodyName") == source_name
        ]
        if len(matches) != 1:
            raise MhrActionRequirementError(f"动作必需源 body 未唯一映射：{source_name}")
        mapping = matches[0]
        evidence = mapping.get("evidence")
        target_name = mapping.get("targetMhrJointName")
        if (
            not isinstance(evidence, dict)
            or evidence.get("status") != "verified"
            or mapping.get("validationStatus") != "passed"
            or not isinstance(target_name, str)
            or target_name not in rig_joint_names
        ):
            raise MhrActionRequirementError(f"动作必需映射未通过证据与目标关节核验：{source_name}")
    excitations = action_plan.get("excitations") if isinstance(action_plan, dict) else None
    if not isinstance(excitations, dict):
        raise MhrActionRequirementError("动作计划缺少肌肉激励")
    for muscle_name in requirement.required_muscle_names:
        profile = muscle_profiles.get(muscle_name)
        if muscle_name not in excitations or not isinstance(profile, Mapping):
            raise MhrActionRequirementError(f"动作必需肌肉未配置：{muscle_name}")
        calibration = profile.get("calibration_record")
        if (
            profile.get("parameter_source_type") not in {"literature", "measured"}
            or not isinstance(calibration, Mapping)
            or calibration.get("decision") != "approved"
            or calibration.get("status") != "active"
            or calibration.get("validation_level") != "biomechanical_validation"
            or calibration.get("review_scope") != "independent_biomechanical_validation"
            or calibration.get("parameter_snapshot_sha256") != profile.get("parameter_snapshot_sha256")
            or calibration.get("evidence_sha256") != profile.get("parameter_source_sha256")
        ):
            raise MhrActionRequirementError(f"动作必需肌肉尚未完成独立生物力学参数验证：{muscle_name}")
