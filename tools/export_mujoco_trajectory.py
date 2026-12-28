#!/usr/bin/env python3
"""导出 MuJoCo 仿真状态轨迹，为后续显式人体骨架映射提供数据。"""
from __future__ import annotations
import argparse, json, math, sys
from pathlib import Path
from typing import Any

class MujocoTrajectoryExportError(RuntimeError):
    """MuJoCo 轨迹导出失败。"""

def _finite(values: Any) -> bool:
    return all(math.isfinite(float(value)) for value in values)

def _quat_conjugate(q: list[float]) -> list[float]:
    return [q[0], -q[1], -q[2], -q[3]]

def _quat_multiply(a: list[float], b: list[float]) -> list[float]:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return [
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ]

def _rotate_vector(q: list[float], vector: list[float]) -> list[float]:
    pure = [0.0, vector[0], vector[1], vector[2]]
    rotated = _quat_multiply(_quat_multiply(q, pure), _quat_conjugate(q))
    return rotated[1:]

def _joint_layout(mujoco: Any, model: Any) -> list[dict[str, Any]]:
    widths = {
        int(mujoco.mjtJoint.mjJNT_FREE): (7, 6, "free"),
        int(mujoco.mjtJoint.mjJNT_BALL): (4, 3, "ball"),
        int(mujoco.mjtJoint.mjJNT_SLIDE): (1, 1, "slide"),
        int(mujoco.mjtJoint.mjJNT_HINGE): (1, 1, "hinge"),
    }
    result = []
    for index in range(model.njnt):
        joint_type = int(model.jnt_type[index])
        if joint_type not in widths:
            raise MujocoTrajectoryExportError(f"不支持的 MuJoCo joint type：{joint_type}")
        qpos_width, dof_width, type_name = widths[joint_type]
        body_index = int(model.jnt_bodyid[index])
        limited = bool(model.jnt_limited[index])
        result.append({
            "index": index,
            "name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, index) or f"joint_{index}",
            "type": type_name,
            "body_index": body_index,
            "body_name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, body_index) or f"body_{body_index}",
            "axis_local": [float(v) for v in model.jnt_axis[index]],
            "anchor_position_local_m": [float(v) for v in model.jnt_pos[index]],
            "limited": limited,
            "range": [float(v) for v in model.jnt_range[index]] if limited else None,
            "range_units": "radians" if type_name == "hinge" else ("meters" if type_name == "slide" else None),
            "qpos_address": int(model.jnt_qposadr[index]),
            "qpos_width": qpos_width,
            "dof_address": int(model.jnt_dofadr[index]),
            "dof_width": dof_width,
        })
    return result

def _load_controls(path: str | Path | None, model: Any, steps: int) -> tuple[str, Any]:
    if path is None:
        return "zero_control_default", None
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MujocoTrajectoryExportError(f"控制文件读取失败：{exc}") from exc
    if not isinstance(payload, dict) or payload.get("mode") not in {"constant", "per_step"}:
        raise MujocoTrajectoryExportError("控制文件 mode 必须是 constant 或 per_step")
    if payload["mode"] == "constant":
        frames = [payload.get("ctrl")]
        source = "user_constant_control_file"
    else:
        frames = payload.get("frames")
        source = "user_per_step_control_file"
        if not isinstance(frames, list) or len(frames) != steps:
            raise MujocoTrajectoryExportError("per_step 控制帧数量必须与仿真步数完全一致")
    normalized = []
    for frame_index, values in enumerate(frames):
        if not isinstance(values, list) or len(values) != model.nu:
            raise MujocoTrajectoryExportError(f"第 {frame_index} 个控制向量维度必须等于 actuator 数量 {model.nu}")
        vector = [float(value) for value in values]
        if not _finite(vector):
            raise MujocoTrajectoryExportError(f"第 {frame_index} 个控制向量包含非有限数值")
        for actuator_index, value in enumerate(vector):
            if bool(model.actuator_ctrllimited[actuator_index]):
                lower, upper = model.actuator_ctrlrange[actuator_index]
                if value < float(lower) or value > float(upper):
                    raise MujocoTrajectoryExportError(
                        f"第 {frame_index} 个控制向量的 actuator {actuator_index} 超出限位"
                    )
        normalized.append(vector)
    return source, normalized[0] if payload["mode"] == "constant" else normalized

def export_mujoco_trajectory(
    model_path: str | Path,
    steps: int,
    frame_stride: int = 1,
    control_file: str | Path | None = None,
) -> dict[str, Any]:
    path = Path(model_path).resolve()
    if not path.is_file():
        raise MujocoTrajectoryExportError(f"MJCF 主模型文件不存在：{path}")
    if not isinstance(steps, int) or isinstance(steps, bool) or steps < 1:
        raise MujocoTrajectoryExportError("仿真步数必须是大于或等于一的整数")
    if not isinstance(frame_stride, int) or isinstance(frame_stride, bool) or frame_stride < 1:
        raise MujocoTrajectoryExportError("帧采样间隔必须是大于或等于一的整数")
    try:
        import mujoco
    except ImportError as exc:
        raise MujocoTrajectoryExportError("未安装 MuJoCo Python 绑定。请安装 tools/mujoco-runtime-requirements.txt") from exc
    try:
        model = mujoco.MjModel.from_xml_path(str(path))
        data = mujoco.MjData(model)
        keyframe_index = 0 if model.nkey > 0 else None
        if keyframe_index is not None:
            mujoco.mj_resetDataKeyframe(model, data, keyframe_index)
        else:
            mujoco.mj_resetData(model, data)
        control_source, controls = _load_controls(control_file, model, steps)
        mujoco.mj_forward(model, data)
    except MujocoTrajectoryExportError:
        raise
    except Exception as exc:
        raise MujocoTrajectoryExportError(f"MuJoCo 模型初始化失败：{type(exc).__name__}: {exc}") from exc

    joint_layout = _joint_layout(mujoco, model)
    body_joint_indices: dict[int, list[int]] = {index: [] for index in range(model.nbody)}
    for joint_index in range(model.njnt):
        body_joint_indices[int(model.jnt_bodyid[joint_index])].append(joint_index)
    body_layout = []
    for index in range(model.nbody):
        name = "world" if index == 0 else (
            mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, index) or f"body_{index}"
        )
        parent_index = -1 if index == 0 else int(model.body_parentid[index])
        parent_name = None if index == 0 else (
            mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, parent_index) or "world"
        )
        body_layout.append({
            "index": index,
            "name": name,
            "parent_index": parent_index,
            "parent_name": parent_name,
            "joint_indices": body_joint_indices[index],
            "joint_names": [
                mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, joint_index) or f"joint_{joint_index}"
                for joint_index in body_joint_indices[index]
            ],
        })
    actuator_layout = [
        {"index": index, "name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_ACTUATOR, index) or f"actuator_{index}"}
        for index in range(model.nu)
    ]

    def capture(frame_index: int) -> dict[str, Any]:
        body_poses = [
            {
                "body_index": index,
                "name": body_layout[index]["name"],
                "position_m": [float(v) for v in data.xpos[index]],
                "orientation_wxyz": [float(v) for v in data.xquat[index]],
            }
            for index in range(model.nbody)
        ]
        body_local_poses = []
        for index in range(model.nbody):
            parent_index = -1 if index == 0 else int(model.body_parentid[index])
            if index == 0:
                local_position = [0.0, 0.0, 0.0]
                local_orientation = [1.0, 0.0, 0.0, 0.0]
            else:
                parent_position = [float(v) for v in data.xpos[parent_index]]
                parent_orientation = [float(v) for v in data.xquat[parent_index]]
                inverse_parent_orientation = _quat_conjugate(parent_orientation)
                displacement = [
                    float(data.xpos[index][axis]) - parent_position[axis]
                    for axis in range(3)
                ]
                local_position = _rotate_vector(inverse_parent_orientation, displacement)
                local_orientation = _quat_multiply(
                    inverse_parent_orientation,
                    [float(v) for v in data.xquat[index]]
                )
            body_local_poses.append({
                "body_index": index,
                "name": body_layout[index]["name"],
                "parent_index": parent_index,
                "parent_name": body_layout[index]["parent_name"],
                "position_m": local_position,
                "orientation_wxyz": local_orientation,
            })
        contacts = []
        for index in range(data.ncon):
            contact = data.contact[index]
            geom1, geom2 = int(contact.geom1), int(contact.geom2)
            contacts.append({
                "geom1_id": geom1,
                "geom1_name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, geom1),
                "geom2_id": geom2,
                "geom2_name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_GEOM, geom2),
                "distance_m": float(contact.dist),
                "position_m": [float(v) for v in contact.pos],
            })
        arrays = [data.qpos, data.qvel, data.act, data.ctrl, data.qacc]
        if not all(_finite(values) for values in arrays):
            raise MujocoTrajectoryExportError(f"第 {frame_index} 帧出现非有限状态数值")
        if not all(_finite(pose["position_m"]) and _finite(pose["orientation_wxyz"]) for pose in body_poses):
            raise MujocoTrajectoryExportError(f"第 {frame_index} 帧出现非有限刚体变换")
        return {
            "frame_index": frame_index,
            "time_seconds": float(data.time),
            "qpos": [float(v) for v in data.qpos],
            "qvel": [float(v) for v in data.qvel],
            "act": [float(v) for v in data.act],
            "ctrl": [float(v) for v in data.ctrl],
            "qacc": [float(v) for v in data.qacc],
            "body_world_poses": body_poses,
            "body_local_poses": body_local_poses,
            "contacts": contacts,
        }

    frames = [capture(0)]
    try:
        for step_index in range(steps):
            if controls is None:
                data.ctrl[:] = 0
            elif control_source == "user_constant_control_file":
                data.ctrl[:] = controls
            else:
                data.ctrl[:] = controls[step_index]
            mujoco.mj_step(model, data)
            if (step_index + 1) % frame_stride == 0 or step_index + 1 == steps:
                frames.append(capture(len(frames)))
    except MujocoTrajectoryExportError:
        raise
    except Exception as exc:
        raise MujocoTrajectoryExportError(f"MuJoCo 轨迹步进失败：{type(exc).__name__}: {exc}") from exc

    return {
        "schema_version": 1,
        "source_engine": "MuJoCo",
        "engine_version": str(mujoco.mj_versionString()),
        "source_model": path.name,
        "initialization": {"method": "first_keyframe" if keyframe_index is not None else "model_default",
                           "keyframe_index": keyframe_index},
        "control_source": control_source,
        "simulation_steps": steps,
        "frame_stride": frame_stride,
        "frame_count": len(frames),
        "joint_layout": joint_layout,
        "body_layout": body_layout,
        "actuator_layout": actuator_layout,
        "frames": frames,
        "mapping_status": "not_mapped_to_mhr",
        "limitations": [
            "默认控制为全零；该轨迹用于验证状态导出和坐标数据链路，不代表肌肉驱动步态或自然动作。",
            "用户控制文件仅提供 open-loop actuator control，不包含闭环控制器或生理动作策略。",
            "body_world_poses 是 MuJoCo 世界坐标中的刚体变换；body_local_poses 是相对父 body 的当前局部变换，不等于未变形的静息姿态。",
            "body_layout 记录 body 父级及其关联 joint 列表；多个 joint 可关联同一 body，不能将每个 joint 直接当作独立 MHR 骨骼。映射前仍需显式坐标基、静息姿态和关节语义审核。",
            "导出器不执行渲染，不推断解剖映射，也不验证人体参数的生理真实性。"
        ],
    }

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出 MuJoCo 模型的关节、肌肉激活、刚体姿态和接触轨迹")
    parser.add_argument("model", help="MJCF 主 XML 文件路径")
    parser.add_argument("--steps", type=int, default=100, help="仿真步数")
    parser.add_argument("--frame-stride", type=int, default=1, help="每隔多少个仿真步导出一帧")
    parser.add_argument("--control-file", help="可选 JSON open-loop 控制输入文件")
    parser.add_argument("--output", required=True, help="输出 JSON 轨迹文件")
    args = parser.parse_args(argv)
    try:
        trajectory = export_mujoco_trajectory(args.model, args.steps, args.frame_stride, args.control_file)
    except (MujocoTrajectoryExportError, OSError) as exc:
        print(f"MuJoCo 轨迹导出失败：{exc}", file=sys.stderr)
        return 2
    Path(args.output).write_text(json.dumps(trajectory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "frame_count": trajectory["frame_count"],
        "simulation_steps": trajectory["simulation_steps"],
        "control_source": trajectory["control_source"],
        "mapping_status": trajectory["mapping_status"],
    }, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
