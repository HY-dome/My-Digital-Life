"""面向沙盒人体的有界、可审计肌肉执行器近似。

这不是经过验证的人体肌肉模型。它使用一阶激活动力学、平滑的力—长度曲线，以及有界的现象学力—速度乘数，在模拟沙盒内生成关节力矩提案。其力—速度响应并非经过校准的 Hill 模型。torque_axis_xyz 是目标关节旋转坐标基中的带符号归一化轴；相反方向的轴可以表示相互对抗的肌肉力矩提案。
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    BodyPoseRecord, BodyRigRecord, MuscleActivationFrameRecord,
    MuscleProfileRecord, SimulationSessionRecord,
)


class MuscleDynamicsError(ValueError):
    """当肌肉配置或激活输入无效时抛出。"""


def _finite_float(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MuscleDynamicsError(f"{label} must be a finite number")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise MuscleDynamicsError(f"{label} must be a finite number") from None
    if not math.isfinite(number):
        raise MuscleDynamicsError(f"{label} must be a finite number")
    return number


def _vector(value, label: str, *, maximum: float = 1.0) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise MuscleDynamicsError(f"{label} must contain exactly three numbers")
    result = []
    for item in value:
        number = _finite_float(item, label)
        if abs(number) > maximum:
            raise MuscleDynamicsError(f"{label} must contain finite bounded numbers")
        result.append(number)
    return result


def _normalize_muscle_parameter_provenance(
    *,
    source_type: str = "assumed",
    source_name: str | None = None,
    source_version: str | None = None,
    source_locator: str | None = None,
    source_license: str | None = None,
    source_sha256: str | None = None,
) -> dict:
    """校验肌肉参数来源元数据；格式完整不等于来源真实性或人体校准通过。"""
    if source_type not in {"assumed", "literature", "measured"}:
        raise MuscleDynamicsError("parameter_source_type must be assumed, literature, or measured")
    fields = {
        "parameter_source_name": (source_name, 240),
        "parameter_source_version": (source_version, 120),
        "parameter_source_locator": (source_locator, 1000),
        "parameter_source_license": (source_license, 240),
    }
    normalized = {}
    for label, (value, maximum) in fields.items():
        if value is not None and (
            not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum
        ):
            raise MuscleDynamicsError(f"{label} must be a non-empty string within {maximum} characters")
        normalized[label] = value.strip() if isinstance(value, str) else None
    if source_type in {"literature", "measured"} and any(value is None for value in normalized.values()):
        raise MuscleDynamicsError(
            "literature or measured muscle parameters require source name, version, locator, and license"
        )
    if source_sha256 is not None:
        if not isinstance(source_sha256, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", source_sha256):
            raise MuscleDynamicsError("parameter_source_sha256 must be a complete 64-character hexadecimal digest")
        source_sha256 = source_sha256.lower()
    return {
        "parameter_source_type": source_type,
        **normalized,
        "parameter_source_sha256": source_sha256,
        "calibration_status": "not_calibrated",
    }


def _bounded_number(value, label: str, low: float, high: float, *, inclusive_low: bool = True) -> float:
    number = _finite_float(value, label)
    if (number < low if inclusive_low else number <= low) or number > high:
        raise MuscleDynamicsError(f"{label} must be within the supported range")
    return number


def _rotate(q: list[float], v: list[float]) -> list[float]:
    x, y, z, w = q
    uv = [y * v[2] - z * v[1], z * v[0] - x * v[2], x * v[1] - y * v[0]]
    uuv = [y * uv[2] - z * uv[1], z * uv[0] - x * uv[2], x * uv[1] - y * uv[0]]
    return [v[i] + 2 * (w * uv[i] + uuv[i]) for i in range(3)]


def _attachment(transform: dict, offset: list[float]) -> list[float]:
    scale = float(transform.get("global_scale", 1.0))
    rotated = _rotate(transform["global_rotation_xyzw"], [v * scale for v in offset])
    return [transform["global_position_m"][i] + rotated[i] for i in range(3)]


def _polyline_length(points: list[list[float]]) -> float:
    if not isinstance(points, list) or len(points) < 2:
        raise MuscleDynamicsError("A muscle path must contain at least two points")
    return sum(
        math.sqrt(sum((points[index + 1][axis] - points[index][axis]) ** 2 for axis in range(3)))
        for index in range(len(points) - 1)
    )


def _resolve_tendon_path_override(
    report: dict, expected_start_m: list[float], expected_end_m: list[float],
    *, endpoint_tolerance_m: float = 1e-4,
) -> tuple[list[list[float]], dict]:
    """验证外部肌腱路径候选，并确保其端点与当前肌肉附着点一致。

    该接口只消费几何候选，不证明解剖正确、实体无穿透或接触力学成立。
    """
    tolerance = _bounded_number(
        endpoint_tolerance_m, "tendon_path_endpoint_tolerance_m", 1e-8, 0.01,
    )
    if not isinstance(report, dict):
        raise MuscleDynamicsError("Tendon path override must be a candidate report")
    report_status = report.get("status")
    if report_status not in {
        "discrete_mesh_edge_candidate",
        "continuous_face_corridor_candidate",
        "generated_corridor_path_candidate",
        "best_supplied_corridor_candidate",
        "generated_tendon_path_chain_candidate",
    }:
        raise MuscleDynamicsError("Tendon path override has an unsupported candidate status")
    candidate = report
    if report_status in {"generated_corridor_path_candidate", "best_supplied_corridor_candidate"}:
        candidate = report.get("selected_candidate")
        if not isinstance(candidate, dict):
            raise MuscleDynamicsError("Tendon path report is missing its selected candidate")
        if candidate.get("status") != "continuous_face_corridor_candidate":
            raise MuscleDynamicsError("Selected tendon path is not a continuous face-corridor candidate")
    elif report_status == "generated_tendon_path_chain_candidate":
        candidate = report.get("selected_candidate")
        if not isinstance(candidate, dict):
            raise MuscleDynamicsError("Tendon path chain report is missing its selected candidate")
        if candidate.get("status") != "continuous_surface_with_free_segments_candidate":
            raise MuscleDynamicsError("Selected tendon path is not a complete free-segment and surface-path candidate")
    raw_points = candidate.get("path_points_m")
    if not isinstance(raw_points, list) or not 2 <= len(raw_points) <= 512:
        raise MuscleDynamicsError("Tendon path candidate must contain 2 to 512 path points")
    points = [_vector(point, f"tendon_path_points_m[{index}]", maximum=100000.0)
              for index, point in enumerate(raw_points)]
    if any(
        math.sqrt(sum((points[index + 1][axis] - points[index][axis]) ** 2 for axis in range(3))) <= 1e-12
        for index in range(len(points) - 1)
    ):
        raise MuscleDynamicsError("Tendon path candidate contains duplicate consecutive points")
    def distance(left, right):
        return math.sqrt(sum((left[axis] - right[axis]) ** 2 for axis in range(3)))
    if distance(points[0], expected_start_m) > tolerance:
        raise MuscleDynamicsError("Tendon path start does not match the current muscle origin")
    if distance(points[-1], expected_end_m) > tolerance:
        raise MuscleDynamicsError("Tendon path end does not match the current muscle insertion")
    search_complete = report.get("search_complete") if report_status in {
        "generated_corridor_path_candidate", "generated_tendon_path_chain_candidate",
    } else None
    if search_complete is not None and not isinstance(search_complete, bool):
        raise MuscleDynamicsError("Tendon path search_complete must be a boolean")
    return points, {
        "source": "external_tendon_geometry_candidate",
        "report_status": report_status,
        "candidate_status": candidate.get("status"),
        "search_complete": search_complete,
        "endpoint_tolerance_m": tolerance,
    }



def _rotate_about_axis(point: list[float], pivot: list[float], axis: list[float], angle: float) -> list[float]:
    """围绕已归一化的世界空间轴旋转一个世界空间点。"""
    offset = [point[i] - pivot[i] for i in range(3)]
    cosine = math.cos(angle)
    sine = math.sin(angle)
    cross = [
        axis[1] * offset[2] - axis[2] * offset[1],
        axis[2] * offset[0] - axis[0] * offset[2],
        axis[0] * offset[1] - axis[1] * offset[0],
    ]
    projection = sum(axis[i] * offset[i] for i in range(3))
    return [
        pivot[i] + offset[i] * cosine + cross[i] * sine
        + axis[i] * projection * (1.0 - cosine)
        for i in range(3)
    ]


def _joint_moves_with_target(hierarchy: list[dict], joint_name: str, target_joint: str) -> bool:
    """判断指定关节是否为目标关节或其后代关节。

    此处要求传入经过校验、以索引寻址的骨架层级。若层级结构畸形或存在歧义，必须拒绝处理，不能静默猜测肌肉端点的运动情况。
    """
    if not isinstance(hierarchy, list) or not hierarchy:
        raise MuscleDynamicsError("A non-empty rig hierarchy is required")
    by_name = {}
    for item in hierarchy:
        if not isinstance(item, dict):
            raise MuscleDynamicsError("Rig hierarchy entries must be objects")
        name, index, parent = item.get("name"), item.get("index"), item.get("parent_index")
        if not isinstance(name, str) or not name or name in by_name:
            raise MuscleDynamicsError("Rig hierarchy joint names must be unique")
        if isinstance(index, bool) or not isinstance(index, int):
            raise MuscleDynamicsError("Rig hierarchy indices must be integers")
        if isinstance(parent, bool) or not isinstance(parent, int):
            raise MuscleDynamicsError("Rig hierarchy parent indices must be integers")
        by_name[name] = (index, parent)
    if joint_name not in by_name or target_joint not in by_name:
        raise MuscleDynamicsError("Endpoint and target joints must exist in the rig hierarchy")
    index_to_parent = {index: parent for index, parent in by_name.values()}
    if len(index_to_parent) != len(by_name):
        raise MuscleDynamicsError("Rig hierarchy indices must be unique")
    if any(parent != -1 and parent not in index_to_parent for parent in index_to_parent.values()):
        raise MuscleDynamicsError("Rig hierarchy contains a missing parent")
    # 返回结果前先校验每一条祖先链，避免提前命中目标关节，
    # 从而掩盖同一链路其他位置存在的错误循环。
    for start in index_to_parent:
        cursor = start
        visited = set()
        while cursor != -1:
            if cursor in visited:
                raise MuscleDynamicsError("Rig hierarchy contains a cycle")
            visited.add(cursor)
            cursor = index_to_parent[cursor]
    cursor = by_name[joint_name][0]
    while cursor != -1:
        if cursor == by_name[target_joint][0]:
            return True
        cursor = index_to_parent[cursor]
    return False


def _estimate_geometric_moment_arm(
    origin_m: list[float], insertion_m: list[float], pivot_m: list[float],
    axis_world: list[float], *, origin_moves: bool, insertion_moves: bool,
    epsilon_rad: float = 1e-5,
) -> float:
    """通过肌腱肌肉路径长度对角度的负导数估计带符号力臂：-dL/dθ。

    端点是否随目标关节运动，必须根据关节层级推导：附着在被旋转关节或其后代上的端点，会围绕该关节的旋转中心运动。结果的正负方向遵循传入的旋转轴基准。
    """
    origin = _vector(origin_m, "origin_m", maximum=100000.0)
    insertion = _vector(insertion_m, "insertion_m", maximum=100000.0)
    pivot = _vector(pivot_m, "pivot_m", maximum=100000.0)
    axis = _vector(axis_world, "axis_world", maximum=1_000_000.0)
    axis_norm = math.sqrt(sum(component * component for component in axis))
    if not math.isfinite(axis_norm) or axis_norm < 1e-8:
        raise MuscleDynamicsError("axis_world cannot be a zero vector or have a non-finite norm")
    axis = [component / axis_norm for component in axis]
    if not isinstance(origin_moves, bool) or not isinstance(insertion_moves, bool):
        raise MuscleDynamicsError("Endpoint movement flags must be booleans")
    epsilon = _bounded_number(epsilon_rad, "epsilon_rad", 1e-7, 1e-2)

    def path_length(angle: float) -> float:
        moved_origin = _rotate_about_axis(origin, pivot, axis, angle) if origin_moves else origin
        moved_insertion = _rotate_about_axis(insertion, pivot, axis, angle) if insertion_moves else insertion
        return math.sqrt(sum((moved_insertion[i] - moved_origin[i]) ** 2 for i in range(3)))

    derivative = (path_length(epsilon) - path_length(-epsilon)) / (2.0 * epsilon)
    return -derivative



def _estimate_polyline_geometric_moment_arm(
    points_m: list[list[float]], axis_world: list[float], pivot_m: list[float],
    moving_flags: list[bool], *, epsilon_rad: float = 1e-5,
) -> float:
    """针对带骨骼导向点的路径，估计总折线长度对关节角度的负导数。"""
    if not isinstance(points_m, list) or len(points_m) < 2 or len(points_m) > 32:
        raise MuscleDynamicsError("A muscle path must contain 2 to 32 points")
    if not isinstance(moving_flags, list) or len(moving_flags) != len(points_m):
        raise MuscleDynamicsError("Every muscle path point needs one movement flag")
    if any(not isinstance(flag, bool) for flag in moving_flags):
        raise MuscleDynamicsError("Muscle path movement flags must be booleans")
    points = [_vector(point, "muscle path point", maximum=100000.0) for point in points_m]
    pivot = _vector(pivot_m, "target pivot", maximum=100000.0)
    axis = _vector(axis_world, "world rotation axis", maximum=1_000_000.0)
    norm = math.sqrt(sum(value * value for value in axis))
    if norm < 1e-8:
        raise MuscleDynamicsError("axis_world cannot be a zero vector")
    axis = [value / norm for value in axis]
    epsilon = _bounded_number(epsilon_rad, "epsilon_rad", 1e-7, 1e-2)

    def path_length(angle: float) -> float:
        posed = [
            _rotate_about_axis(point, pivot, axis, angle) if moves else point
            for point, moves in zip(points, moving_flags)
        ]
        return sum(
            math.sqrt(sum((posed[index + 1][axis_i] - posed[index][axis_i]) ** 2 for axis_i in range(3)))
            for index in range(len(posed) - 1)
        )

    return -(path_length(epsilon) - path_length(-epsilon)) / (2.0 * epsilon)


def _estimate_profile_geometric_moment_arm(
    hierarchy: list[dict], global_transforms: list[dict], *,
    origin_joint: str, insertion_joint: str, target_joint: str,
    origin_offset_m: list[float], insertion_offset_m: list[float],
    torque_axis_xyz: list[float], via_points: list[dict] | None = None,
) -> float:
    """根据当前姿态的骨架，在目标关节轴基准下估计带符号力臂。

    配置中的旋转轴以目标关节局部坐标表示。有限差分实验前会将其旋转到世界空间；返回的带符号标量仍遵循原局部坐标轴的正方向。
    """
    if not isinstance(global_transforms, list) or not global_transforms:
        raise MuscleDynamicsError("A non-empty set of posed global transforms is required")
    transforms = {}
    for item in global_transforms:
        if not isinstance(item, dict):
            raise MuscleDynamicsError("Global transforms must contain objects")
        name = item.get("name")
        if not isinstance(name, str) or not name or name in transforms:
            raise MuscleDynamicsError("Global transform joint names must be unique")
        transforms[name] = item
    required = (origin_joint, insertion_joint, target_joint)
    if any(name not in transforms for name in required):
        raise MuscleDynamicsError("Muscle endpoints and target must exist in the posed rig")
    axis_local = _vector(torque_axis_xyz, "torque_axis_xyz")
    axis_norm = math.sqrt(sum(component * component for component in axis_local))
    if axis_norm < 1e-8:
        raise MuscleDynamicsError("torque_axis_xyz cannot be a zero vector")
    axis_local = [component / axis_norm for component in axis_local]
    target_transform = transforms[target_joint]
    rotation = target_transform.get("global_rotation_xyzw")
    if not isinstance(rotation, (list, tuple)) or len(rotation) != 4:
        raise MuscleDynamicsError("Target joint must provide a valid global quaternion")
    axis_world = _rotate(list(rotation), axis_local)
    points = [
        _attachment(transforms[origin_joint], _vector(origin_offset_m, "origin_offset_m"))
    ]
    moving_flags = [_joint_moves_with_target(hierarchy, origin_joint, target_joint)]
    if via_points is None:
        via_points = []
    if not isinstance(via_points, list) or len(via_points) > 30:
        raise MuscleDynamicsError("via_points must contain at most 30 guide points")
    for index, guide in enumerate(via_points):
        if not isinstance(guide, dict):
            raise MuscleDynamicsError("Each muscle guide point must be an object")
        joint_name = guide.get("joint_name")
        if not isinstance(joint_name, str) or joint_name not in transforms:
            raise MuscleDynamicsError("Each muscle guide point must reference a posed rig joint")
        offset = _vector(guide.get("offset_m"), f"via_points[{index}].offset_m")
        points.append(_attachment(transforms[joint_name], offset))
        moving_flags.append(_joint_moves_with_target(hierarchy, joint_name, target_joint))
    points.append(_attachment(
        transforms[insertion_joint], _vector(insertion_offset_m, "insertion_offset_m"),
    ))
    moving_flags.append(_joint_moves_with_target(hierarchy, insertion_joint, target_joint))
    pivot = _vector(target_transform.get("global_position_m"), "target pivot", maximum=100000.0)
    return _estimate_polyline_geometric_moment_arm(points, axis_world, pivot, moving_flags)

def _force_velocity_factor(
    fiber_velocity_m_s: float,
    optimal_fiber_length_m: float,
    *,
    max_shortening_velocity_l0_s: float = 10.0,
    eccentric_gain_scale_l0_s: float = 0.25,
    max_eccentric_factor: float = 1.5,
) -> float:
    """返回有界的现象学力—速度乘数。

    负速度表示肌纤维缩短，正速度表示肌纤维拉长。这条有意简化且带上下限的曲线不是经过校准的 Hill 型肌肉模型，不能解释为临床生理数据。
    """
    velocity = _bounded_number(fiber_velocity_m_s, "fiber_velocity_m_s", -100.0, 100.0)
    optimal = _bounded_number(optimal_fiber_length_m, "optimal_fiber_length_m", 1e-4, 1.0)
    shortening_limit = _bounded_number(max_shortening_velocity_l0_s, "max_shortening_velocity_l0_s", 0.1, 20.0)
    eccentric_scale = _bounded_number(eccentric_gain_scale_l0_s, "eccentric_gain_scale_l0_s", 0.01, 2.0)
    eccentric_cap = _bounded_number(max_eccentric_factor, "max_eccentric_factor", 1.0, 2.0)
    normalized_velocity = velocity / optimal
    if normalized_velocity < 0.0:
        return max(0.0, min(1.0, 1.0 + normalized_velocity / shortening_limit))
    return min(
        eccentric_cap,
        1.0 + (eccentric_cap - 1.0) * (1.0 - math.exp(-normalized_velocity / eccentric_scale)),
    )

def _compute_muscle_force_n(
    *,
    activation: float,
    max_isometric_force_n: float,
    force_length_factor: float,
    force_velocity_factor: float,
    pennation_angle_rad: float,
) -> float:
    """计算沙盒肌纤维力分量；只保证数值边界与公式一致，不代表生理校准。"""
    activation_value = _bounded_number(activation, "activation", 0.0, 1.0)
    maximum_force = _bounded_number(max_isometric_force_n, "max_isometric_force_n", 0.0, 10000.0)
    length_factor = _bounded_number(force_length_factor, "force_length_factor", 0.0, 1.0)
    velocity_factor = _bounded_number(force_velocity_factor, "force_velocity_factor", 0.0, 2.0)
    pennation = _bounded_number(pennation_angle_rad, "pennation_angle_rad", 0.0, 1.499)
    force = (
        activation_value * maximum_force * length_factor
        * velocity_factor * math.cos(pennation)
    )
    if not math.isfinite(force) or force < 0.0:
        raise MuscleDynamicsError("Computed muscle force must be finite and non-negative")
    return force


def _muscle_torque_nm(force_n: float, moment_arm_m: float) -> float:
    """计算有符号标量力矩幅值；不包含关节坐标轴或解剖方向验证。"""
    force = _bounded_number(force_n, "force_n", 0.0, 20000.0)
    # Geometric arms are derived from the current rig scale and can exceed
    # the configured fixed-arm profile bound; retain a finite 2 m safety cap.
    moment_arm = _bounded_number(moment_arm_m, "moment_arm_m", -2.0, 2.0)
    torque = force * moment_arm
    if not math.isfinite(torque):
        raise MuscleDynamicsError("Computed muscle torque must be finite")
    return torque


def configure_muscle_profile(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    name: str, origin_joint: str, insertion_joint: str, target_joint: str,
    max_isometric_force_n: float, optimal_fiber_length_m: float,
    tendon_slack_length_m: float, pennation_angle_rad: float,
    moment_arm_m: float, torque_axis_xyz: list[float],
    origin_offset_m: list[float] | None = None,
    insertion_offset_m: list[float] | None = None,
    activation_tau_s: float = 0.04,
    moment_arm_mode: str = "fixed",
    via_points: list[dict] | None = None,
    joint_contributions: list[dict] | None = None,
    parameter_source_type: str = "assumed",
    parameter_source_name: str | None = None,
    parameter_source_version: str | None = None,
    parameter_source_locator: str | None = None,
    parameter_source_license: str | None = None,
    parameter_source_sha256: str | None = None,
) -> dict:
    provenance = _normalize_muscle_parameter_provenance(
        source_type=parameter_source_type,
        source_name=parameter_source_name,
        source_version=parameter_source_version,
        source_locator=parameter_source_locator,
        source_license=parameter_source_license,
        source_sha256=parameter_source_sha256,
    )
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise MuscleDynamicsError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise MuscleDynamicsError("Body rig not found for this life and simulation")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise MuscleDynamicsError("Muscle name must contain 1 to 120 characters")
    joint_names = {joint["name"] for joint in rig.hierarchy}
    if any(joint not in joint_names for joint in (origin_joint, insertion_joint, target_joint)):
        raise MuscleDynamicsError("Muscle attachments and target must reference joints in this rig")
    if origin_joint == insertion_joint:
        raise MuscleDynamicsError("Muscle origin and insertion must be different joints")
    axis = _vector(torque_axis_xyz, "torque_axis_xyz")
    axis_norm = math.sqrt(sum(v * v for v in axis))
    if axis_norm < 1e-8:
        raise MuscleDynamicsError("torque_axis_xyz cannot be a zero vector")
    axis = [v / axis_norm for v in axis]
    maximum_force = _bounded_number(max_isometric_force_n, "max_isometric_force_n", 0, 10000, inclusive_low=False)
    optimal_length = _bounded_number(optimal_fiber_length_m, "optimal_fiber_length_m", 0, 1, inclusive_low=False)
    slack_length = _bounded_number(tendon_slack_length_m, "tendon_slack_length_m", 0, 2)
    pennation = _bounded_number(pennation_angle_rad, "pennation_angle_rad", 0, 1.499)
    moment_arm = _bounded_number(moment_arm_m, "moment_arm_m", 0.001, 0.2)
    if moment_arm_mode not in {"fixed", "geometric"}:
        raise MuscleDynamicsError("moment_arm_mode must be fixed or geometric")
    tau = _bounded_number(activation_tau_s, "activation_tau_s", 0.01, 2)
    origin_offset = _vector(origin_offset_m or [0, 0, 0], "origin_offset_m")
    insertion_offset = _vector(insertion_offset_m or [0, 0, 0], "insertion_offset_m")
    if via_points is None:
        via_points = []
    if not isinstance(via_points, list) or len(via_points) > 30:
        raise MuscleDynamicsError("via_points must contain at most 30 guide points")
    normalized_via_points = []
    for index, guide in enumerate(via_points):
        if not isinstance(guide, dict):
            raise MuscleDynamicsError("Each muscle guide point must be an object")
        joint_name = guide.get("joint_name")
        if not isinstance(joint_name, str) or joint_name not in joint_names:
            raise MuscleDynamicsError(f"via_points[{index}] references an unknown rig joint")
        normalized_via_points.append({
            "joint_name": joint_name,
            "offset_m": _vector(guide.get("offset_m"), f"via_points[{index}].offset_m"),
        })
    if joint_contributions is None:
        joint_contributions = []
    if not isinstance(joint_contributions, list) or len(joint_contributions) > 16:
        raise MuscleDynamicsError("joint_contributions must contain at most 16 targets")
    normalized_contributions = []
    seen_targets = set()
    for index, contribution in enumerate(joint_contributions):
        if not isinstance(contribution, dict):
            raise MuscleDynamicsError("Each joint contribution must be an object")
        target = contribution.get("target_joint")
        if not isinstance(target, str) or target not in joint_names:
            raise MuscleDynamicsError(f"joint_contributions[{index}] references an unknown rig joint")
        if target in seen_targets:
            raise MuscleDynamicsError("A muscle cannot define duplicate target joints")
        seen_targets.add(target)
        contribution_axis = _vector(contribution.get("torque_axis_xyz"), f"joint_contributions[{index}].torque_axis_xyz")
        axis_length = math.sqrt(sum(value * value for value in contribution_axis))
        if axis_length < 1e-8:
            raise MuscleDynamicsError("Joint contribution torque axis cannot be zero")
        normalized_contributions.append({
            "target_joint": target,
            "torque_axis_xyz": [value / axis_length for value in contribution_axis],
        })
    if normalized_contributions and moment_arm_mode != "geometric":
        raise MuscleDynamicsError("Multi-joint contributions require geometric moment-arm mode")
    if normalized_contributions and target_joint in seen_targets:
        raise MuscleDynamicsError("duplicate target joints: legacy target_joint must not duplicate a multi-joint target")
    existing = db.scalar(select(MuscleProfileRecord).where(
        MuscleProfileRecord.rig_id == rig_id, MuscleProfileRecord.name == name.strip(),
    ))
    if existing is not None:
        raise MuscleDynamicsError("A muscle with this name already exists on the rig")
    record = MuscleProfileRecord(
        muscle_id=str(uuid4()), rig_id=rig_id, entity_id=entity_id,
        name=name.strip(), origin_joint=origin_joint, insertion_joint=insertion_joint,
        target_joint=target_joint, torque_axis_xyz=axis,
        origin_offset_m=origin_offset, insertion_offset_m=insertion_offset,
        max_isometric_force_n=maximum_force, optimal_fiber_length_m=optimal_length,
        tendon_slack_length_m=slack_length, pennation_angle_rad=pennation,
        moment_arm_m=moment_arm, moment_arm_mode=moment_arm_mode,
        via_points=normalized_via_points,
        joint_contributions=normalized_contributions,
        activation_tau_s=tau, created_at=datetime.now(timezone.utc),
        **provenance,
    )
    db.add(record)
    db.commit()
    return {
        "muscle_id": record.muscle_id, "rig_id": rig_id, "entity_id": entity_id,
        "name": record.name, "origin_joint": origin_joint,
        "insertion_joint": insertion_joint, "target_joint": target_joint,
        "moment_arm_mode": record.moment_arm_mode,
        "via_points": record.via_points,
        "joint_contributions": record.joint_contributions,
        "parameter_provenance": {
            "source_type": record.parameter_source_type,
            "source_name": record.parameter_source_name,
            "source_version": record.parameter_source_version,
            "source_locator": record.parameter_source_locator,
            "source_license": record.parameter_source_license,
            "source_sha256": record.parameter_source_sha256,
            "calibration_status": record.calibration_status,
        },
        "actuator_eligibility": "sandbox_only_unverified_parameters",
    }


def step_muscle_activation(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    excitations: dict[str, float], delta_seconds: float, commit: bool = True,
    tendon_path_overrides: dict[str, dict] | None = None,
    current_tendon_surface_revisions: dict[str, dict] | None = None,
    tendon_path_endpoint_tolerance_m: float = 1e-4,
) -> dict:
    """推进肌肉激活动力学；可选消费与当前附着端点吻合的外部路径候选。

    外部路径必须携带身体姿态、骨骼资产和几何版本；三者必须与服务端
    为本步解析的当前版本一致。路径只替换本步几何长度输入，不代表真实
    肌腱解剖或接触力学。
    """
    dt = _bounded_number(delta_seconds, "delta_seconds", 0.001, 0.25)
    endpoint_tolerance = _bounded_number(
        tendon_path_endpoint_tolerance_m, "tendon_path_endpoint_tolerance_m", 1e-8, 0.01,
    )
    if tendon_path_overrides is None:
        tendon_path_overrides = {}
    if not isinstance(tendon_path_overrides, dict) or len(tendon_path_overrides) > 256:
        raise MuscleDynamicsError("tendon_path_overrides must be a bounded map of muscle names to path reports")
    if any(not isinstance(name, str) or not name or len(name) > 120 for name in tendon_path_overrides):
        raise MuscleDynamicsError("Tendon path override keys must be non-empty muscle names")
    if current_tendon_surface_revisions is None:
        current_tendon_surface_revisions = {}
    if (
        not isinstance(current_tendon_surface_revisions, dict)
        or len(current_tendon_surface_revisions) > 256
    ):
        raise MuscleDynamicsError(
            "current_tendon_surface_revisions must be a bounded map of muscle names to current revisions"
        )
    if any(
        not isinstance(name, str) or not name or len(name) > 120
        for name in current_tendon_surface_revisions
    ):
        raise MuscleDynamicsError("Current tendon surface revision keys must be non-empty muscle names")
    for revision_pair in current_tendon_surface_revisions.values():
        if not isinstance(revision_pair, dict):
            raise MuscleDynamicsError("Current tendon surface revisions must include asset_revision and geometry_revision")
        for revision_key in ("asset_revision", "geometry_revision"):
            revision_value = revision_pair.get(revision_key)
            if (
                isinstance(revision_value, bool)
                or not isinstance(revision_value, int)
                or revision_value < 0
            ):
                raise MuscleDynamicsError(
                    f"Current tendon surface {revision_key} must be a non-negative integer"
                )
    if set(current_tendon_surface_revisions) - set(tendon_path_overrides):
        raise MuscleDynamicsError("Current tendon surface revisions may only be supplied for overridden muscles")
    if not isinstance(excitations, dict) or len(excitations) > 256:
        raise MuscleDynamicsError("excitations must be a bounded map of muscle names to values")
    if any(not isinstance(name, str) or len(name) > 120 for name in excitations):
        raise MuscleDynamicsError("Excitation keys must be muscle names")
    for value in excitations.values():
        _bounded_number(value, "excitation", 0, 1)
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise MuscleDynamicsError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise MuscleDynamicsError("Body rig not found for this life and simulation")
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.rig_id == rig_id,
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if latest_pose is None:
        raise MuscleDynamicsError("A persisted body pose is required before muscle activation")
    profiles = db.scalars(select(MuscleProfileRecord).where(
        MuscleProfileRecord.rig_id == rig_id,
        MuscleProfileRecord.entity_id == entity_id,
    ).order_by(MuscleProfileRecord.name)).all()
    known_names = {profile.name for profile in profiles}
    if set(excitations) - known_names:
        raise MuscleDynamicsError("Excitation contains an unknown muscle name")
    if set(tendon_path_overrides) - known_names:
        raise MuscleDynamicsError("Tendon path override contains an unknown muscle name")
    transforms = {item["name"]: item for item in latest_pose.global_transforms}
    torque_by_joint = {}
    muscle_results = []
    now = datetime.now(timezone.utc)
    for profile in profiles:
        excitation = float(excitations.get(profile.name, 0.0))
        previous = db.scalar(select(MuscleActivationFrameRecord).where(
            MuscleActivationFrameRecord.muscle_id == profile.muscle_id,
            MuscleActivationFrameRecord.entity_id == entity_id,
            MuscleActivationFrameRecord.simulation_id == simulation_id,
        ).order_by(MuscleActivationFrameRecord.revision.desc()).limit(1))
        old_activation = previous.activation if previous else 0.0
        activation = excitation + (old_activation - excitation) * math.exp(-dt / profile.activation_tau_s)
        path_points = [
            _attachment(transforms[profile.origin_joint], profile.origin_offset_m)
        ]
        for guide in profile.via_points or []:
            path_points.append(_attachment(
                transforms[guide["joint_name"]], guide["offset_m"],
            ))
        path_points.append(_attachment(
            transforms[profile.insertion_joint], profile.insertion_offset_m,
        ))
        tendon_path_metadata = {
            "source": "rig_joint_attachments_and_via_points",
            "report_status": None,
            "candidate_status": None,
            "search_complete": None,
            "endpoint_tolerance_m": None,
            "body_pose_revision": latest_pose.revision,
        }
        if profile.name in tendon_path_overrides:
            bound_override = tendon_path_overrides[profile.name]
            if not isinstance(bound_override, dict):
                raise MuscleDynamicsError(
                    "Tendon path override must include body_pose_revision and report"
                )
            bound_revision = bound_override.get("body_pose_revision")
            if (
                isinstance(bound_revision, bool)
                or not isinstance(bound_revision, int)
                or bound_revision < 0
            ):
                raise MuscleDynamicsError(
                    "Tendon path override body_pose_revision must be a non-negative integer"
                )
            if bound_revision != latest_pose.revision:
                raise MuscleDynamicsError(
                    "Tendon path override pose revision is stale: "
                    f"candidate {bound_revision}, current {latest_pose.revision}"
                )
            bound_asset_revision = bound_override.get("asset_revision")
            bound_geometry_revision = bound_override.get("geometry_revision")
            current_surface_revision = current_tendon_surface_revisions.get(profile.name)
            if current_surface_revision is None:
                raise MuscleDynamicsError(
                    "Tendon path override requires server-resolved current surface revisions"
                )
            for revision_key, revision_value in (
                ("asset_revision", bound_asset_revision),
                ("geometry_revision", bound_geometry_revision),
            ):
                if (
                    isinstance(revision_value, bool)
                    or not isinstance(revision_value, int)
                    or revision_value < 0
                ):
                    raise MuscleDynamicsError(
                        f"Tendon path override {revision_key} must be a non-negative integer"
                    )
                if revision_value != current_surface_revision[revision_key]:
                    raise MuscleDynamicsError(
                        f"Tendon path override {revision_key} is stale: "
                        f"candidate {revision_value}, current {current_surface_revision[revision_key]}"
                    )
            path_points, tendon_path_metadata = _resolve_tendon_path_override(
                bound_override.get("report"),
                path_points[0], path_points[-1],
                endpoint_tolerance_m=endpoint_tolerance,
            )
            tendon_path_metadata["body_pose_revision"] = bound_revision
            tendon_path_metadata["asset_revision"] = bound_asset_revision
            tendon_path_metadata["geometry_revision"] = bound_geometry_revision
        mt_length = _polyline_length(path_points)
        fiber_length = max(0.001, mt_length - profile.tendon_slack_length_m) / max(0.01, math.cos(profile.pennation_angle_rad))
        normalized_length = fiber_length / profile.optimal_fiber_length_m
        previous_fiber_length = (
            previous.normalized_fiber_length * profile.optimal_fiber_length_m
            if previous is not None else fiber_length
        )
        fiber_velocity = (fiber_length - previous_fiber_length) / dt
        force_length = math.exp(-((normalized_length - 1.0) / 0.45) ** 2)
        force_velocity = _force_velocity_factor(
            fiber_velocity, profile.optimal_fiber_length_m,
        )
        force = _compute_muscle_force_n(
            activation=activation,
            max_isometric_force_n=profile.max_isometric_force_n,
            force_length_factor=force_length,
            force_velocity_factor=force_velocity,
            pennation_angle_rad=profile.pennation_angle_rad,
        )
        targets = [{"target_joint": profile.target_joint, "torque_axis_xyz": profile.torque_axis_xyz, "moment_arm_mode": profile.moment_arm_mode}]
        targets.extend({"target_joint": item["target_joint"], "torque_axis_xyz": item["torque_axis_xyz"], "moment_arm_mode": "geometric"} for item in (profile.joint_contributions or []))
        frame_joint_torques = {}
        primary_moment_arm = profile.moment_arm_m
        primary_torque = _muscle_torque_nm(force, primary_moment_arm)
        for target_index, target in enumerate(targets):
            if target["moment_arm_mode"] == "geometric":
                target_moment_arm = _estimate_profile_geometric_moment_arm(
                    rig.hierarchy, latest_pose.global_transforms,
                    origin_joint=profile.origin_joint, insertion_joint=profile.insertion_joint,
                    target_joint=target["target_joint"], origin_offset_m=profile.origin_offset_m,
                    insertion_offset_m=profile.insertion_offset_m, torque_axis_xyz=target["torque_axis_xyz"],
                    via_points=profile.via_points,
                )
            else:
                target_moment_arm = profile.moment_arm_m
            target_torque = _muscle_torque_nm(force, target_moment_arm)
            if target_index == 0:
                primary_moment_arm, primary_torque = target_moment_arm, target_torque
            vector = [component * target_torque for component in target["torque_axis_xyz"]]
            target_name = target["target_joint"]
            frame_joint_torques[target_name] = vector
            joint_torque = torque_by_joint.setdefault(target_name, [0.0, 0.0, 0.0])
            for axis_index in range(3):
                joint_torque[axis_index] += vector[axis_index]
        torque, moment_arm = primary_torque, primary_moment_arm
        current_revision = db.scalar(select(func.max(MuscleActivationFrameRecord.revision)).where(
            MuscleActivationFrameRecord.muscle_id == profile.muscle_id,
        )) or 0
        revision = int(current_revision) + 1
        frame = MuscleActivationFrameRecord(
            frame_id=str(uuid4()), muscle_id=profile.muscle_id, rig_id=rig_id,
            simulation_id=simulation_id, entity_id=entity_id, revision=revision,
            body_pose_revision=latest_pose.revision,
            excitation=excitation, activation=activation,
            musculotendon_length_m=mt_length, normalized_fiber_length=normalized_length,
            fiber_velocity_m_s=fiber_velocity,
            force_length_factor=force_length, force_velocity_factor=force_velocity,
            force_n=force, torque_nm=torque,
            joint_torque_vectors_nm=frame_joint_torques, created_at=now,
        )
        db.add(frame)
        muscle_results.append({
            "muscle_id": profile.muscle_id, "name": profile.name,
            "excitation": excitation, "activation": activation,
            "musculotendon_length_m": mt_length,
            "tendon_path_source": tendon_path_metadata["source"],
            "tendon_path_report_status": tendon_path_metadata["report_status"],
            "tendon_path_candidate_status": tendon_path_metadata["candidate_status"],
            "tendon_path_search_complete": tendon_path_metadata["search_complete"],
            "tendon_path_body_pose_revision": tendon_path_metadata["body_pose_revision"],
            "tendon_path_asset_revision": tendon_path_metadata.get("asset_revision"),
            "tendon_path_geometry_revision": tendon_path_metadata.get("geometry_revision"),
            "normalized_fiber_length": normalized_length,
            "fiber_velocity_m_s": fiber_velocity,
            "force_length_factor": force_length,
            "force_velocity_factor": force_velocity,
            "force_n": force, "moment_arm_m": moment_arm,
            "moment_arm_mode": profile.moment_arm_mode,
            "torque_nm": torque, "target_joint": profile.target_joint,
            "joint_torque_vectors_nm": frame_joint_torques,
            "parameter_provenance": {
                "source_type": profile.parameter_source_type,
                "source_name": profile.parameter_source_name,
                "source_version": profile.parameter_source_version,
                "source_locator": profile.parameter_source_locator,
                "source_license": profile.parameter_source_license,
                "source_sha256": profile.parameter_source_sha256,
                "calibration_status": profile.calibration_status,
            },
            "actuator_eligibility": "sandbox_only_unverified_parameters",
        })
    if commit:
        db.commit()
    return {
        "rig_id": rig_id, "simulation_id": simulation_id,
        "body_pose_revision": latest_pose.revision,
        "delta_seconds": dt, "muscles": muscle_results,
        "joint_torque_vectors_nm": torque_by_joint,
        "actuator_status": "sandbox_proposal_only",
    }
