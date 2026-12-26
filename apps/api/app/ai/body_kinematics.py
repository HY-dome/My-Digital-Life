"""Deterministic articulated-body rig validation, joint limits and forward kinematics.

This is a sandbox kinematic layer. It does not claim muscle dynamics, inverse
kinematics, contact solving, or biomechanical accuracy.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import BodyPoseRecord, BodyRigRecord, SimulationSessionRecord, WorldObjectRecord


class BodyKinematicsError(ValueError):
    """Raised when an articulated body definition or pose is invalid."""


def _finite_float(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BodyKinematicsError(f"{label} must contain finite numbers")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise BodyKinematicsError(f"{label} must contain finite numbers") from None
    if not math.isfinite(number):
        raise BodyKinematicsError(f"{label} must contain finite numbers")
    return number


def _finite_vector(value, length: int, label: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise BodyKinematicsError(f"{label} must contain exactly {length} numbers")
    return [_finite_float(component, label) for component in value]


def _normalize_quaternion(value, label: str) -> list[float]:
    q = _finite_vector(value, 4, label)
    norm = math.sqrt(sum(v * v for v in q))
    if not math.isfinite(norm) or norm < 1e-8:
        raise BodyKinematicsError(f"{label} must have a finite, non-zero norm")
    return [v / norm for v in q]


def _qmul(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]


def _qrotate(q: list[float], v: list[float]) -> list[float]:
    # Unit-quaternion vector rotation without allocating intermediate objects.
    u = q[:3]
    uv = [
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    ]
    uuv = [
        u[1] * uv[2] - u[2] * uv[1],
        u[2] * uv[0] - u[0] * uv[2],
        u[0] * uv[1] - u[1] * uv[0],
    ]
    return [v[i] + 2.0 * (q[3] * uv[i] + uuv[i]) for i in range(3)]


def _quaternion_to_euler_xyz(q: list[float]) -> list[float]:
    x, y, z, w = q
    sinr = 2.0 * (w * x + y * z)
    cosr = 1.0 - 2.0 * (x * x + y * y)
    roll = math.atan2(sinr, cosr)
    sinp = 2.0 * (w * y - z * x)
    pitch = math.copysign(math.pi / 2, sinp) if abs(sinp) >= 1 else math.asin(sinp)
    siny = 2.0 * (w * z + x * y)
    cosy = 1.0 - 2.0 * (y * y + z * z)
    yaw = math.atan2(siny, cosy)
    return [roll, pitch, yaw]


def _euler_xyz_to_quaternion(e: list[float]) -> list[float]:
    cx, cy, cz = (math.cos(v / 2.0) for v in e)
    sx, sy, sz = (math.sin(v / 2.0) for v in e)
    return [
        sx * cy * cz - cx * sy * sz,
        cx * sy * cz + sx * cy * sz,
        cx * cy * sz - sx * sy * cz,
        cx * cy * cz + sx * sy * sz,
    ]


def _validated_hierarchy(joints: list[dict]) -> tuple[list[dict], list[dict], list[int]]:
    if not isinstance(joints, list) or not 1 <= len(joints) <= 512:
        raise BodyKinematicsError("A body rig must contain 1 to 512 joints")
    hierarchy, rest_pose, parents = [], [], []
    names = set()
    roots = 0
    for index, joint in enumerate(joints):
        if not isinstance(joint, dict):
            raise BodyKinematicsError("Joint entries must be objects")
        joint_index = joint.get("index")
        if isinstance(joint_index, bool) or not isinstance(joint_index, int) or joint_index != index:
            raise BodyKinematicsError("Joint indices must be contiguous and ordered integers")
        name = joint.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 120 or name in names:
            raise BodyKinematicsError(f"Joint {index} must have a unique non-empty name")
        names.add(name)
        parent = joint.get("parent_index")
        if isinstance(parent, bool) or not isinstance(parent, int) or parent < -1 or parent >= len(joints) or parent == index:
            raise BodyKinematicsError(f"Joint {name} has an invalid parent index")
        roots += parent == -1
        position = _finite_vector(joint.get("local_position_m"), 3, f"{name}.local_position_m")
        rotation = _normalize_quaternion(joint.get("local_rotation_xyzw"), f"{name}.local_rotation_xyzw")
        if any(abs(v) > 100 for v in position):
            raise BodyKinematicsError(f"Joint {name} rest offset exceeds 100 meters")
        parents.append(parent)
        hierarchy.append({"index": index, "name": name, "parent_index": parent})
        local_scale = _finite_float(joint.get("local_scale", 1.0), f"Joint {name} local_scale")
        if not 0.001 <= local_scale <= 1000:
            raise BodyKinematicsError(f"Joint {name} local_scale must be finite and within bounds")
        rest_pose.append({"local_position_m": position, "local_rotation_xyzw": rotation, "local_scale": local_scale})
    if roots != 1:
        raise BodyKinematicsError("A body rig must have exactly one root")
    state = [0] * len(joints)
    order = []
    def visit(index: int):
        if state[index] == 1:
            raise BodyKinematicsError("Body rig hierarchy contains a cycle")
        if state[index] == 2:
            return
        state[index] = 1
        parent = parents[index]
        if parent != -1:
            visit(parent)
        state[index] = 2
        order.append(index)
    for index in range(len(joints)):
        visit(index)
    return hierarchy, rest_pose, order


def _validated_limits(joint_limits: dict, hierarchy: list[dict]) -> dict:
    if not isinstance(joint_limits, dict) or len(joint_limits) > len(hierarchy):
        raise BodyKinematicsError("joint_limits must be a bounded object keyed by joint name")
    known = {joint["name"] for joint in hierarchy}
    result = {}
    for name, bounds in joint_limits.items():
        if name not in known or not isinstance(bounds, dict):
            raise BodyKinematicsError(f"Unknown joint or invalid limits for {name}")
        lower = _finite_vector(bounds.get("min", [-math.pi] * 3), 3, f"{name}.min")
        upper = _finite_vector(bounds.get("max", [math.pi] * 3), 3, f"{name}.max")
        if any(lo < -math.pi or hi > math.pi or lo > hi for lo, hi in zip(lower, upper)):
            raise BodyKinematicsError(f"Joint limits for {name} must be ordered within [-pi, pi]")
        result[name] = {"min": lower, "max": upper}
    return result


def register_body_rig(
    db: Session, *, entity_id: str, simulation_id: str, object_id: str,
    joints: list[dict], rig_format: str = "generic_local_v1",
    joint_limits: dict | None = None,
) -> dict:
    if rig_format not in {"generic_local_v1", "mhr_global_converted_v1"}:
        raise BodyKinematicsError("Unsupported body rig format")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise BodyKinematicsError("A running simulation owned by this life is required")
    obj = db.scalar(select(WorldObjectRecord).where(
        WorldObjectRecord.object_id == object_id,
        WorldObjectRecord.simulation_id == simulation_id,
        WorldObjectRecord.entity_id == entity_id,
        WorldObjectRecord.is_active.is_(True),
        WorldObjectRecord.kind == "agent",
    ))
    if obj is None:
        raise BodyKinematicsError("A rig must attach to an active agent object in this simulation")
    existing = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.object_id == object_id,
    ))
    if existing is not None:
        raise BodyKinematicsError("This agent already has a registered body rig")
    hierarchy, rest_pose, order = _validated_hierarchy(joints)
    limits = _validated_limits(joint_limits or {}, hierarchy)
    record = BodyRigRecord(
        rig_id=str(uuid4()), simulation_id=simulation_id, entity_id=entity_id,
        object_id=object_id, rig_format=rig_format, joint_count=len(hierarchy),
        hierarchy=hierarchy, rest_pose=rest_pose, joint_limits=limits,
        created_at=datetime.now(timezone.utc),
    )
    db.add(record)
    db.commit()
    return {
        "rig_id": record.rig_id, "simulation_id": simulation_id,
        "entity_id": entity_id, "object_id": object_id,
        "rig_format": rig_format, "joint_count": len(hierarchy),
        "joint_order": order,
    }


def apply_body_pose(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    rotations: dict[str, list[float]], root_position_m: list[float] | None = None,
    commit: bool = True,
) -> dict:
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise BodyKinematicsError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise BodyKinematicsError("Body rig not found for this life and simulation")
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if root_position_m is None:
        root_translation = list(latest_pose.root_position_m or [0.0, 0.0, 0.0]) if latest_pose else [0.0, 0.0, 0.0]
    else:
        root_translation = _finite_vector(root_position_m, 3, "root_position_m")
        if any(abs(value) > 100000 for value in root_translation):
            raise BodyKinematicsError("root_position_m exceeds supported world bounds")
    if not isinstance(rotations, dict) or len(rotations) > rig.joint_count:
        raise BodyKinematicsError("rotations must be a bounded map of joint names to quaternions")
    names = {joint["name"] for joint in rig.hierarchy}
    if any(name not in names for name in rotations):
        raise BodyKinematicsError("Pose contains a joint name not present in this rig")
    requested = {name: _normalize_quaternion(value, f"{name}.rotation") for name, value in rotations.items()}
    order = []
    by_index = {joint["index"]: joint for joint in rig.hierarchy}
    for index in range(rig.joint_count):
        order.append(index)
    parent_order = []
    visited = set()
    def visit(index: int):
        if index in visited:
            return
        parent = by_index[index]["parent_index"]
        if parent != -1:
            visit(parent)
        visited.add(index)
        parent_order.append(index)
    for index in order:
        visit(index)

    local_transforms = [None] * rig.joint_count
    global_transforms = [None] * rig.joint_count
    limit_hits = []
    for index in parent_order:
        joint = by_index[index]
        name = joint["name"]
        rest = rig.rest_pose[index]
        delta = requested.get(name, [0.0, 0.0, 0.0, 1.0])
        euler = _quaternion_to_euler_xyz(delta)
        bounds = rig.joint_limits.get(name, {"min": [-math.pi] * 3, "max": [math.pi] * 3})
        clamped = [min(max(value, bounds["min"][axis]), bounds["max"][axis]) for axis, value in enumerate(euler)]
        if any(abs(clamped[axis] - euler[axis]) > 1e-8 for axis in range(3)):
            limit_hits.append({"joint": name, "requested_euler_xyz": euler, "applied_euler_xyz": clamped})
        applied_delta = _euler_xyz_to_quaternion(clamped)
        local_q = _qmul(rest["local_rotation_xyzw"], applied_delta)
        norm = math.sqrt(sum(v * v for v in local_q))
        local_q = [v / norm for v in local_q]
        local_p = rest["local_position_m"]
        local_scale = rest.get("local_scale", 1.0)
        parent = joint["parent_index"]
        if parent == -1:
            global_p = [local_p[axis] + root_translation[axis] for axis in range(3)]
            global_q = local_q
            global_scale = local_scale
        else:
            parent_global = global_transforms[parent]
            scaled_offset = [value * parent_global["global_scale"] for value in local_p]
            rotated = _qrotate(parent_global["global_rotation_xyzw"], scaled_offset)
            global_p = [parent_global["global_position_m"][axis] + rotated[axis] for axis in range(3)]
            global_q = _qmul(parent_global["global_rotation_xyzw"], local_q)
            qnorm = math.sqrt(sum(v * v for v in global_q))
            global_q = [v / qnorm for v in global_q]
            global_scale = parent_global["global_scale"] * local_scale
        local_transforms[index] = {
            "index": index, "name": name, "parent_index": parent,
            "local_position_m": local_p, "local_rotation_xyzw": local_q,
            "local_scale": local_scale,
        }
        global_transforms[index] = {
            "index": index, "name": name, "parent_index": parent,
            "global_position_m": global_p, "global_rotation_xyzw": global_q,
            "global_scale": global_scale,
        }
    revision = int(latest_pose.revision if latest_pose else 0) + 1
    now = datetime.now(timezone.utc)
    pose = BodyPoseRecord(
        pose_id=str(uuid4()), rig_id=rig_id, simulation_id=simulation_id,
        entity_id=entity_id, revision=revision, requested_rotations=requested,
        root_position_m=root_translation, applied_local_transforms=local_transforms, global_transforms=global_transforms,
        limit_hits=limit_hits, created_at=now,
    )
    db.add(pose)
    if commit:
        db.commit()
    return {
        "pose_id": pose.pose_id, "rig_id": rig_id, "revision": revision,
        "root_position_m": root_translation, "joint_count": rig.joint_count, "local_transforms": local_transforms,
        "global_transforms": global_transforms, "limit_hits": limit_hits,
    }


def register_mhr_body_rig(
    db: Session, *, entity_id: str, simulation_id: str, object_id: str,
    skeleton: dict, joint_limits: dict | None = None,
) -> dict:
    """Convert an MHR global XYZW skeleton into validated local rest transforms."""
    if not isinstance(skeleton, dict) or skeleton.get("space") != "global":
        raise BodyKinematicsError("MHR skeleton must declare global transform space")
    if skeleton.get("coordinate_units") != "meters" or skeleton.get("quaternion_order") != "xyzw":
        raise BodyKinematicsError("MHR skeleton must use meters and XYZW quaternions")
    if skeleton.get("scale_semantics") != "uniform_multiplicative":
        raise BodyKinematicsError("Unsupported MHR scale semantics")
    joints = skeleton.get("joints")
    joint_count = skeleton.get("joint_count")
    if (not isinstance(joints, list) or isinstance(joint_count, bool) or
            not isinstance(joint_count, int) or joint_count != len(joints)):
        raise BodyKinematicsError("MHR joint count does not match its joint list")
    count = len(joints)
    if not 1 <= count <= 512:
        raise BodyKinematicsError("MHR skeleton must contain 1 to 512 joints")
    names = set()
    parents = []
    positions = []
    rotations = []
    scales = []
    for index, joint in enumerate(joints):
        if (not isinstance(joint, dict) or isinstance(joint.get("index"), bool) or
                not isinstance(joint.get("index"), int) or joint.get("index") != index):
            raise BodyKinematicsError("MHR joint indices must be contiguous and ordered")
        name = joint.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise BodyKinematicsError("MHR joint names must be unique and non-empty")
        names.add(name)
        parent = joint.get("parent_index")
        if isinstance(parent, bool) or not isinstance(parent, int) or parent < -1 or parent >= count or parent == index:
            raise BodyKinematicsError(f"Invalid parent for MHR joint {name}")
        position = _finite_vector(joint.get("global_position_m"), 3, f"{name}.global_position_m")
        rotation = _normalize_quaternion(joint.get("global_rotation_xyzw"), f"{name}.global_rotation_xyzw")
        scale = joint.get("global_scale")
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(float(scale)) or not 0.001 <= float(scale) <= 1000:
            raise BodyKinematicsError(f"Invalid global scale for MHR joint {name}")
        parents.append(parent)
        positions.append(position)
        rotations.append(rotation)
        scales.append(float(scale))
    if parents.count(-1) != 1:
        raise BodyKinematicsError("MHR skeleton must have exactly one root")
    state = [0] * count
    order = []
    def visit(index):
        if state[index] == 1:
            raise BodyKinematicsError("MHR skeleton hierarchy contains a cycle")
        if state[index] == 2:
            return
        state[index] = 1
        if parents[index] != -1:
            visit(parents[index])
        state[index] = 2
        order.append(index)
    for index in range(count):
        visit(index)
    local = [None] * count
    for index in order:
        parent = parents[index]
        if parent == -1:
            local[index] = {
                "index": index, "name": joints[index]["name"], "parent_index": -1,
                "local_position_m": positions[index],
                "local_rotation_xyzw": rotations[index], "local_scale": scales[index],
            }
            continue
        inverse_parent = [-rotations[parent][0], -rotations[parent][1], -rotations[parent][2], rotations[parent][3]]
        delta = [positions[index][axis] - positions[parent][axis] for axis in range(3)]
        local_position = [value / scales[parent] for value in _qrotate(inverse_parent, delta)]
        local_rotation = _qmul(inverse_parent, rotations[index])
        local[index] = {
            "index": index, "name": joints[index]["name"], "parent_index": parent,
            "local_position_m": local_position,
            "local_rotation_xyzw": _normalize_quaternion(local_rotation, "MHR local rotation"),
            "local_scale": scales[index] / scales[parent],
        }
    result = register_body_rig(
        db, entity_id=entity_id, simulation_id=simulation_id, object_id=object_id,
        joints=local, rig_format="mhr_global_converted_v1", joint_limits=joint_limits,
    )
    result["source_skeleton_space"] = "global"
    result["stored_skeleton_space"] = "local"
    return result




def apply_mhr_skeleton_pose(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    skeleton: dict, expected_revision: int | None = None, commit: bool = True,
) -> dict:
    """Apply an MHR global skeleton frame to a previously registered sandbox rig.

    The adapter accepts rotation/root-translation updates only. It rejects
    changed joint identity, hierarchy, scale, or parent-relative bone offsets;
    those require a different rig or an explicit retargeting contract.
    """
    if not isinstance(skeleton, dict) or skeleton.get("space") != "global":
        raise BodyKinematicsError("MHR skeleton must declare global transform space")
    if skeleton.get("coordinate_units") != "meters" or skeleton.get("quaternion_order") != "xyzw":
        raise BodyKinematicsError("MHR skeleton must use meters and XYZW quaternions")
    if skeleton.get("scale_semantics") != "uniform_multiplicative":
        raise BodyKinematicsError("Unsupported MHR scale semantics")

    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None or rig.rig_format != "mhr_global_converted_v1":
        raise BodyKinematicsError("An MHR-converted body rig is required")
    if expected_revision is not None:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise BodyKinematicsError("expected_revision must be a non-negative integer")
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        if session is None or session.status != "running":
            raise BodyKinematicsError("A running simulation owned by this life is required")
        latest_pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.entity_id == entity_id,
            BodyPoseRecord.simulation_id == simulation_id,
            BodyPoseRecord.rig_id == rig_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        actual_revision = latest_pose.revision if latest_pose is not None else 0
        if actual_revision != expected_revision:
            raise BodyKinematicsError(
                f"MHR frame revision conflict: expected {expected_revision}, current {actual_revision}"
            )
    joints = skeleton.get("joints")
    if (not isinstance(joints, list) or isinstance(skeleton.get("joint_count"), bool) or
            not isinstance(skeleton.get("joint_count"), int) or
            skeleton.get("joint_count") != len(joints) or len(joints) != rig.joint_count):
        raise BodyKinematicsError("MHR frame joint count does not match the registered rig")

    by_index = {joint["index"]: joint for joint in rig.hierarchy}
    rest_by_index = rig.rest_pose
    names = set()
    parents = []
    positions = []
    rotations = []
    scales = []
    for index, joint in enumerate(joints):
        if (not isinstance(joint, dict) or isinstance(joint.get("index"), bool) or
                not isinstance(joint.get("index"), int) or joint.get("index") != index):
            raise BodyKinematicsError("MHR frame joint indices must be contiguous and ordered")
        name = joint.get("name")
        parent = joint.get("parent_index")
        expected = by_index.get(index)
        if expected is None or name != expected["name"] or parent != expected["parent_index"]:
            raise BodyKinematicsError("MHR frame joint identity or hierarchy differs from the registered rig")
        if name in names:
            raise BodyKinematicsError("MHR frame joint names must be unique")
        names.add(name)
        if isinstance(parent, bool) or not isinstance(parent, int) or parent < -1 or parent >= rig.joint_count or parent == index:
            raise BodyKinematicsError(f"Invalid parent for MHR joint {name}")
        positions.append(_finite_vector(joint.get("global_position_m"), 3, f"{name}.global_position_m"))
        rotations.append(_normalize_quaternion(joint.get("global_rotation_xyzw"), f"{name}.global_rotation_xyzw"))
        scale = joint.get("global_scale")
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(float(scale)) or not 0.001 <= float(scale) <= 1000:
            raise BodyKinematicsError(f"Invalid global scale for MHR joint {name}")
        scales.append(float(scale))
        parents.append(parent)

    if parents.count(-1) != 1:
        raise BodyKinematicsError("MHR frame must contain exactly one root")
    state = [0] * rig.joint_count
    order = []
    def visit(index: int):
        if state[index] == 1:
            raise BodyKinematicsError("MHR frame hierarchy contains a cycle")
        if state[index] == 2:
            return
        state[index] = 1
        parent = parents[index]
        if parent != -1:
            visit(parent)
        state[index] = 2
        order.append(index)
    for index in range(rig.joint_count):
        visit(index)

    local_positions = [None] * rig.joint_count
    local_rotations = [None] * rig.joint_count
    expected_global_scales = [None] * rig.joint_count
    root_translation = None
    delta_rotations = {}
    for index in order:
        parent = parents[index]
        rest = rest_by_index[index]
        if parent == -1:
            local_positions[index] = list(rest["local_position_m"])
            local_rotations[index] = rotations[index]
            expected_global_scales[index] = float(rest.get("local_scale", 1.0))
            root_translation = [
                positions[index][axis] - rest["local_position_m"][axis]
                for axis in range(3)
            ]
        else:
            parent_inverse = [
                -rotations[parent][0], -rotations[parent][1],
                -rotations[parent][2], rotations[parent][3],
            ]
            offset = [positions[index][axis] - positions[parent][axis] for axis in range(3)]
            parent_scale = scales[parent]
            local_positions[index] = [
                value / parent_scale for value in _qrotate(parent_inverse, offset)
            ]
            local_rotations[index] = _normalize_quaternion(
                _qmul(parent_inverse, rotations[index]), "MHR local rotation",
            )
            expected_global_scales[index] = (
                expected_global_scales[parent] * float(rest.get("local_scale", 1.0))
            )

        if not all(math.isfinite(value) for value in local_positions[index]):
            raise BodyKinematicsError("MHR frame produced a non-finite parent-relative joint offset")
        if not math.isfinite(expected_global_scales[index]) or expected_global_scales[index] > 1000:
            raise BodyKinematicsError("MHR frame produced an unsupported accumulated joint scale")
        if any(
            abs(local_positions[index][axis] - rest["local_position_m"][axis]) > 1e-4
            for axis in range(3)
        ):
            raise BodyKinematicsError(
                f"MHR frame changes the registered bone offset for joint {by_index[index]['name']}"
            )
        if abs(scales[index] - expected_global_scales[index]) > 1e-4 * max(1.0, expected_global_scales[index]):
            raise BodyKinematicsError(
                f"MHR frame scale differs from the registered rig for joint {by_index[index]['name']}"
            )
        rest_rotation = _normalize_quaternion(
            rest["local_rotation_xyzw"], "registered MHR rest rotation",
        )
        rest_inverse = [-rest_rotation[0], -rest_rotation[1], -rest_rotation[2], rest_rotation[3]]
        delta_rotations[by_index[index]["name"]] = _normalize_quaternion(
            _qmul(rest_inverse, local_rotations[index]),
            "MHR pose delta rotation",
        )

    if (root_translation is None or not all(math.isfinite(value) for value in root_translation) or
            any(abs(value) > 100000 for value in root_translation)):
        raise BodyKinematicsError("MHR root translation is outside supported world bounds")

    result = apply_body_pose(
        db, entity_id=entity_id, simulation_id=simulation_id, rig_id=rig_id,
        rotations=delta_rotations, root_position_m=root_translation, commit=commit,
    )
    result["source_skeleton_space"] = "global"
    result["source_skeleton_joint_count"] = rig.joint_count
    return result


def interpolate_joint_rotations(
    start: dict[str, list[float]], end: dict[str, list[float]], alpha: float,
) -> dict[str, list[float]]:
    """Shortest-arc quaternion SLERP for a complete pair of joint keyframes."""
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not math.isfinite(float(alpha)) or not 0.0 <= float(alpha) <= 1.0:
        raise BodyKinematicsError("Interpolation alpha must be finite and between 0 and 1")
    if not isinstance(start, dict) or not isinstance(end, dict) or set(start) != set(end):
        raise BodyKinematicsError("Keyframes must contain the same joint names")
    result = {}
    t = float(alpha)
    for name in sorted(start):
        a = _normalize_quaternion(start[name], f"{name}.start_rotation")
        b = _normalize_quaternion(end[name], f"{name}.end_rotation")
        dot = sum(a[index] * b[index] for index in range(4))
        if dot < 0.0:
            b = [-value for value in b]
            dot = -dot
        dot = min(1.0, max(-1.0, dot))
        if dot > 0.9995:
            blended = [a[index] + t * (b[index] - a[index]) for index in range(4)]
        else:
            theta = math.acos(dot)
            sin_theta = math.sin(theta)
            left = math.sin((1.0 - t) * theta) / sin_theta
            right = math.sin(t * theta) / sin_theta
            blended = [left * a[index] + right * b[index] for index in range(4)]
        result[name] = _normalize_quaternion(blended, f"{name}.interpolated_rotation")
    return result
