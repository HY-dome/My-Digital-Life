"""肌肉参数审核快照：覆盖全部参与力学计算的配置与来源字段。"""
from __future__ import annotations

import hashlib
import json


def muscle_parameter_evidence_snapshot(profile) -> dict:
    """返回可哈希的完整参数快照；不包含审核状态之外的外部推断。"""
    return {
        "muscle_id": profile.muscle_id,
        "rig_id": profile.rig_id,
        "entity_id": profile.entity_id,
        "name": profile.name,
        "origin_joint": profile.origin_joint,
        "insertion_joint": profile.insertion_joint,
        "target_joint": profile.target_joint,
        "torque_axis_xyz": profile.torque_axis_xyz,
        "origin_offset_m": profile.origin_offset_m,
        "insertion_offset_m": profile.insertion_offset_m,
        "via_points": profile.via_points,
        "joint_contributions": profile.joint_contributions,
        "max_isometric_force_n": profile.max_isometric_force_n,
        "optimal_fiber_length_m": profile.optimal_fiber_length_m,
        "tendon_slack_length_m": profile.tendon_slack_length_m,
        "pennation_angle_rad": profile.pennation_angle_rad,
        "moment_arm_m": profile.moment_arm_m,
        "moment_arm_mode": profile.moment_arm_mode,
        "activation_tau_s": profile.activation_tau_s,
        "parameter_source_type": profile.parameter_source_type,
        "parameter_source_name": profile.parameter_source_name,
        "parameter_source_version": profile.parameter_source_version,
        "parameter_source_locator": profile.parameter_source_locator,
        "parameter_source_license": profile.parameter_source_license,
        "parameter_source_sha256": profile.parameter_source_sha256,
        "calibration_status": profile.calibration_status,
        "created_at": profile.created_at.isoformat(),
    }


def muscle_parameter_evidence_sha256(snapshot: dict) -> str:
    payload = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
