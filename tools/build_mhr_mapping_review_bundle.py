#!/usr/bin/env python3
"""从本地 MuJoCo 轨迹与 MHR Runtime 导出物生成未映射的人工审核工作表。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any


class MappingBundleError(RuntimeError):
    """映射审核材料生成失败。"""


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MappingBundleError(f"无法读取 JSON 文件 {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise MappingBundleError(f"JSON 根节点必须是对象：{path}")
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise MappingBundleError(f"无法计算文件 SHA-256：{path}: {exc}") from exc
    return digest.hexdigest()


def finite_vector(value: Any, length: int, label: str) -> list[float]:
    if not isinstance(value, list) or len(value) != length:
        raise MappingBundleError(f"{label} 必须是长度为 {length} 的数组")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
        raise MappingBundleError(f"{label} 包含非有限数值")
    return [float(v) for v in value]


def normalized_quaternion(value: Any, label: str) -> list[float]:
    q = finite_vector(value, 4, label)
    norm = math.sqrt(sum(v * v for v in q))
    if norm < 1e-8 or abs(norm - 1.0) > 1e-3:
        raise MappingBundleError(f"{label} 必须是已归一化的非零四元数")
    return q


def validate_source(trajectory: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if trajectory.get("schema_version") != 1 or trajectory.get("source_engine") != "MuJoCo":
        raise MappingBundleError("源轨迹必须是 schema_version=1 的 MuJoCo 导出文件")
    bodies = trajectory.get("body_layout")
    frames = trajectory.get("frames")
    joint_layout = trajectory.get("joint_layout")
    if not isinstance(bodies, list) or len(bodies) < 2 or not isinstance(frames, list) or not frames:
        raise MappingBundleError("MuJoCo 导出文件必须包含 body_layout 和至少一帧轨迹")
    if trajectory.get("frame_count") != len(frames):
        raise MappingBundleError("MuJoCo frame_count 与 frames 数量不一致")
    if not isinstance(joint_layout, list):
        raise MappingBundleError("MuJoCo 导出文件缺少 joint_layout")
    names: set[str] = set()
    roots = 0
    source_bodies: list[dict[str, Any]] = []
    body_joint_indices: list[list[int]] = []
    for index, body in enumerate(bodies):
        if not isinstance(body, dict) or body.get("index") != index:
            raise MappingBundleError(f"MuJoCo body_layout 第 {index} 项索引无效")
        name = body.get("name")
        parent = body.get("parent_index")
        parent_name = body.get("parent_name")
        joint_names = body.get("joint_names")
        joint_indices = body.get("joint_indices")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise MappingBundleError(f"MuJoCo body 名称为空或重复：索引 {index}")
        names.add(name)
        if isinstance(parent, bool) or not isinstance(parent, int) or parent < -1 or parent >= len(bodies) or parent == index:
            raise MappingBundleError(f"MuJoCo body {name} 的 parent_index 无效")
        if parent == -1:
            roots += 1
            if parent_name is not None or index != 0 or name != "world":
                raise MappingBundleError("MuJoCo 根 body 必须是索引 0 的 world，父索引 -1、父名称 null")
        elif parent >= index or bodies[parent].get("name") != parent_name:
            raise MappingBundleError(f"MuJoCo body {name} 的父级索引/名称不一致或父级尚未定义")
        if (not isinstance(joint_names, list) or any(not isinstance(item, str) or not item.strip() for item in joint_names)
                or not isinstance(joint_indices, list) or len(joint_indices) != len(joint_names)
                or any(isinstance(item, bool) or not isinstance(item, int) or item < 0 or item >= len(joint_layout) for item in joint_indices)):
            raise MappingBundleError(f"MuJoCo body {name} 的 joint_names/joint_indices 无效")
        body_joint_indices.append(list(joint_indices))
        source_bodies.append({
            "bodyName": name,
            "parentBodyName": parent_name,
            "jointNames": list(joint_names),
            "disposition": "pending_manual_review",
            "review_reason": "需人工审核解剖语义、层级、局部坐标系及 MHR 目标；未自动建立映射。",
        })
    if roots != 1:
        raise MappingBundleError("MuJoCo body_layout 必须且只能有一个 world 根节点")

    expected_joint_indices: list[list[int]] = [[] for _ in bodies]
    seen_joint_names: set[str] = set()
    for index, joint in enumerate(joint_layout):
        if not isinstance(joint, dict) or joint.get("index") != index:
            raise MappingBundleError(f"MuJoCo joint_layout 第 {index} 项索引无效")
        joint_name = joint.get("name")
        body_index = joint.get("body_index")
        if not isinstance(joint_name, str) or not joint_name.strip() or joint_name in seen_joint_names:
            raise MappingBundleError(f"MuJoCo joint 名称为空或重复：索引 {index}")
        seen_joint_names.add(joint_name)
        if isinstance(body_index, bool) or not isinstance(body_index, int) or body_index < 0 or body_index >= len(bodies):
            raise MappingBundleError(f"MuJoCo joint {joint_name} 的 body_index 无效")
        if joint.get("body_name") != bodies[body_index]["name"]:
            raise MappingBundleError(f"MuJoCo joint {joint_name} 的 body_name 与 body_index 不一致")
        expected_joint_indices[body_index].append(index)
    for index, body in enumerate(bodies):
        if body_joint_indices[index] != expected_joint_indices[index]:
            raise MappingBundleError(f"MuJoCo body {body['name']} 的 joint_indices 与 joint_layout 不一致")
        expected_names = [joint_layout[joint_index]["name"] for joint_index in body_joint_indices[index]]
        if body["joint_names"] != expected_names:
            raise MappingBundleError(f"MuJoCo body {body['name']} 的 joint_names 与 joint_layout 不一致")

    previous_time = -math.inf
    first: dict[str, Any] | None = None
    for frame_index, frame in enumerate(frames):
        if not isinstance(frame, dict) or frame.get("frame_index") != frame_index:
            raise MappingBundleError(f"MuJoCo 轨迹帧索引无效：{frame_index}")
        timestamp = frame.get("time_seconds")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)) or not math.isfinite(timestamp):
            raise MappingBundleError(f"MuJoCo 第 {frame_index} 帧时间戳无效")
        if timestamp <= previous_time:
            raise MappingBundleError("MuJoCo 轨迹时间戳必须严格递增")
        previous_time = float(timestamp)
        poses = frame.get("body_local_poses")
        if not isinstance(poses, list) or len(poses) != len(bodies):
            raise MappingBundleError(f"MuJoCo 第 {frame_index} 帧 body_local_poses 数量与 body_layout 不一致")
        for index, (body, pose) in enumerate(zip(bodies, poses)):
            if (not isinstance(pose, dict) or pose.get("body_index") != index
                    or pose.get("name") != body["name"]
                    or pose.get("parent_index") != body["parent_index"]
                    or pose.get("parent_name") != body["parent_name"]):
                raise MappingBundleError(f"MuJoCo 第 {frame_index} 帧与 body_layout 的拓扑不一致：索引 {index}")
            position = finite_vector(pose.get("position_m"), 3, f"第 {frame_index} 帧 {body['name']}.position_m")
            rotation = normalized_quaternion(pose.get("orientation_wxyz"), f"第 {frame_index} 帧 {body['name']}.orientation_wxyz")
            if frame_index == 0:
                source_bodies[index]["restLocalPositionM"] = position
                # 将 MuJoCo WXYZ 转为模板 RigSkeleton 使用的 XYZW。
                source_bodies[index]["restLocalQuaternion"] = [rotation[1], rotation[2], rotation[3], rotation[0]]
        if frame_index == 0:
            first = frame

    initialization = trajectory.get("initialization")
    if not isinstance(initialization, dict) or initialization.get("method") not in {"first_keyframe", "model_default"}:
        raise MappingBundleError("MuJoCo 初始化来源缺失或不受支持")
    return source_bodies, {
        "frame_index": first.get("frame_index"),
        "timestamp_seconds": first.get("time_seconds"),
        "initialization_method": initialization["method"],
        "keyframe_index": initialization.get("keyframe_index"),
        "warning": "首帧是源模型 keyframe/model default 参考姿态，不自动等同于人体解剖中立姿态。",
    }


def validate_mhr(rig: dict[str, Any], report: dict[str, Any], rig_path: Path) -> list[dict[str, Any]]:
    joints = rig.get("joints")
    if not isinstance(joints, list) or len(joints) != 127:
        raise MappingBundleError("MHR rest rig 必须包含恰好 127 个关节")
    file_hashes = report.get("files_sha256")
    if not isinstance(file_hashes, dict):
        raise MappingBundleError("MHR export-report.json 缺少 files_sha256 对象")
    expected_hash = file_hashes.get("mhr-rest-rig.json")
    actual_hash = sha256_file(rig_path)
    if not isinstance(expected_hash, str) or actual_hash != expected_hash:
        raise MappingBundleError("MHR rest rig 文件 SHA-256 与 export-report.json 不一致")
    if report.get("joint_count") != 127:
        raise MappingBundleError("MHR export-report.json 的 joint_count 必须为 127")
    if any(not isinstance(joint, dict) for joint in joints):
        raise MappingBundleError("MHR rest rig 包含无效关节对象")
    names: set[str] = set()
    roots = 0
    normalized = []
    for index, joint in enumerate(joints):
        if not isinstance(joint, dict) or not isinstance(joint.get("name"), str) or not joint["name"].strip() or joint["name"] in names:
            raise MappingBundleError(f"MHR 关节名称无效或重复：索引 {index}")
        names.add(joint["name"])
        parent = joint.get("parentIndex")
        if isinstance(parent, bool) or not isinstance(parent, int) or parent < -1 or parent >= 127 or parent == index:
            raise MappingBundleError(f"MHR 关节 {joint['name']} 的父索引无效")
        if parent == -1:
            roots += 1
        position = finite_vector(joint.get("position"), 3, f"MHR {joint['name']}.position")
        quaternion = normalized_quaternion(joint.get("quaternion"), f"MHR {joint['name']}.quaternion")
        scale = finite_vector(joint.get("scale"), 3, f"MHR {joint['name']}.scale")
        if any(component <= 0 for component in scale):
            raise MappingBundleError(f"MHR {joint['name']}.scale 必须全部大于零")
        parent_name = None if parent == -1 else joints[parent].get("name")
        normalized.append({
            "index": index,
            "name": joint["name"],
            "parentIndex": parent,
            "parent_index": parent,
            "parent_name": parent_name,
            "position": position,
            "quaternion": quaternion,
            "scale": scale,
        })
    if roots != 1:
        raise MappingBundleError("MHR rest rig 必须且只能有一个根节点")
    states = [0] * 127
    def visit(index: int) -> None:
        if states[index] == 1:
            raise MappingBundleError("MHR rest rig 层级存在循环")
        if states[index] == 2:
            return
        states[index] = 1
        parent = normalized[index]["parent_index"]
        if parent >= 0:
            visit(parent)
        states[index] = 2
    for index in range(127):
        visit(index)
    return normalized


def build_bundle(trajectory_path: Path, rig_path: Path, report_path: Path, source_commit: str, source_model_path: Path | None = None) -> dict[str, Any]:
    trajectory = read_json(trajectory_path)
    rig = read_json(rig_path)
    report = read_json(report_path)
    source_bodies, reference = validate_source(trajectory)
    target_joints = validate_mhr(rig, report, rig_path)
    if not isinstance(source_commit, str) or len(source_commit) != 40 or any(c not in "0123456789abcdefABCDEF" for c in source_commit):
        raise MappingBundleError("--source-commit 必须是 40 位 Git commit SHA")
    source_hash = sha256_file(source_model_path) if source_model_path else None
    return {
        "schema_version": 1,
        "generated_by": "tools/build_mhr_mapping_review_bundle.py",
        "source_model": {
            "name": trajectory.get("source_model"),
            "version": trajectory.get("engine_version"),
            "model_file": trajectory.get("source_model"),
            "commit": source_commit.lower(),
            "sha256": source_hash,
        },
        "source_reference_pose": "first_exported_keyframe_requires_review",
        "source_reference_pose_details": reference,
        "source_body_count": len(source_bodies),
        "target_rig": {"joint_count": 127, "joints": target_joints},
        "source_body_inventory": source_bodies,
        "mappings": [],
        "explicitly_unmapped_bodies": [],
        "rules": [
            "本文件是待人工审核工作表，不是已完成的解剖映射。",
            "不得按数组索引、名称相似或位置近似自动建立映射。",
            "每个非 world 源 body 必须经人工审核后映射，或记录明确未映射原因。",
            "旋转坐标基与平移坐标基必须分别校准、分别记录。",
            "审核证据必须绑定源模型 commit、源模型 SHA-256、源参考 keyframe 和目标 MHR rest rig SHA-256。",
            "未完成独立姿态验证的映射不得标记为 ready。",
        ],
        "provenance": {
            "mujoco_trajectory_sha256": sha256_file(trajectory_path),
            "mhr_rest_rig_sha256": sha256_file(rig_path),
            "mhr_export_report_sha256": sha256_file(report_path),
            "mhr_runtime_exported_at_utc": report.get("exported_at_utc"),
            "mhr_joint_count": report.get("joint_count"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 MuJoCo MS-Human-700 到 MHR 的未映射人工审核工作表")
    parser.add_argument("--trajectory", required=True, type=Path, help="export_mujoco_trajectory.py 生成的 JSON")
    parser.add_argument("--mhr-rig", required=True, type=Path, help="export_mhr_retarget_reference.py 生成的 mhr-rest-rig.json")
    parser.add_argument("--mhr-report", required=True, type=Path, help="同次 MHR 导出的 export-report.json")
    parser.add_argument("--source-commit", required=True, help="固定的 MS-Human-700 上游 Git commit SHA")
    parser.add_argument("--source-model-file", required=True, type=Path, help="本地原始 MJCF 主文件，用于计算并登记 SHA-256")
    parser.add_argument("--output", required=True, type=Path, help="审核工作表 JSON 输出路径")
    args = parser.parse_args()
    bundle = build_bundle(args.trajectory, args.mhr_rig, args.mhr_report, args.source_commit, args.source_model_file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "source_body_count": bundle["source_body_count"],
        "target_joint_count": bundle["target_rig"]["joint_count"],
        "mapping_count": len(bundle["mappings"]),
        "status": "pending_manual_review",
        "source_reference_pose": bundle["source_reference_pose"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except MappingBundleError as exc:
        print(f"映射审核材料生成失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
