#!/usr/bin/env python3
"""从本机 MHR Runtime 导出重定向验收参考数据；仅使用 Python 标准库。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def request_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            if response.status != 200:
                raise RuntimeError(f"{method} {url} 返回 HTTP {response.status}")
            value = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} 返回 HTTP {exc.code}: {body[:1000]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接 MHR Runtime：{exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{method} {url} 返回值不是 JSON 对象")
    return value


def finite_vector(value: Any, length: int, label: str) -> list[float]:
    if not isinstance(value, list) or len(value) != length:
        raise RuntimeError(f"{label} 必须是长度为 {length} 的数组")
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
            raise RuntimeError(f"{label} 包含非有限数值")
        result.append(float(item))
    return result


def q_normalize(q: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in q))
    if norm < 1e-10:
        raise RuntimeError("MHR 骨架包含零四元数")
    return [v / norm for v in q]


def q_multiply(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]


def q_rotate(q: list[float], v: list[float]) -> list[float]:
    # q * (v, 0) * conjugate(q)，输入 q 已归一化。
    xyz = q_multiply(q, [v[0], v[1], v[2], 0.0])
    rotated = q_multiply(xyz, [-q[0], -q[1], -q[2], q[3]])
    return rotated[:3]


def validate_local_rig_roundtrip(
    local_joints: list[dict[str, Any]],
    source_positions: list[list[float]],
    source_rotations: list[list[float]],
    source_scales: list[float],
    parents: list[int],
) -> dict[str, Any]:
    """重建 global 变换并量化 local/global 往返误差。"""
    count = len(local_joints)
    if not (
        count == len(source_positions) == len(source_rotations) ==
        len(source_scales) == len(parents)
    ):
        raise RuntimeError("MHR Rig 往返验证输入长度不一致")
    state = [0] * count
    order: list[int] = []

    def visit(index: int) -> None:
        if state[index] == 1:
            raise RuntimeError("MHR local Rig 层级存在循环")
        if state[index] == 2:
            return
        state[index] = 1
        parent = parents[index]
        if parent >= 0:
            visit(parent)
        state[index] = 2
        order.append(index)

    for index in range(count):
        visit(index)

    reconstructed_positions: list[list[float] | None] = [None] * count
    reconstructed_rotations: list[list[float] | None] = [None] * count
    reconstructed_scales: list[float | None] = [None] * count
    for index in order:
        local = local_joints[index]
        parent = parents[index]
        local_position = finite_vector(local["position"], 3, f"local[{index}].position")
        local_rotation = q_normalize(finite_vector(local["quaternion"], 4, f"local[{index}].quaternion"))
        local_scale = finite_vector(local["scale"], 3, f"local[{index}].scale")
        if max(local_scale) - min(local_scale) > 1e-8 or local_scale[0] <= 0:
            raise RuntimeError(f"MHR local Rig joint {index} has unsupported non-uniform scale")
        if parent == -1:
            reconstructed_positions[index] = local_position
            reconstructed_rotations[index] = local_rotation
            reconstructed_scales[index] = local_scale[0]
            continue
        parent_position = reconstructed_positions[parent]
        parent_rotation = reconstructed_rotations[parent]
        parent_scale = reconstructed_scales[parent]
        if parent_position is None or parent_rotation is None or parent_scale is None:
            raise RuntimeError(f"MHR local Rig joint {index} parent was not reconstructed")
        offset = q_rotate(parent_rotation, [value * parent_scale for value in local_position])
        reconstructed_positions[index] = [
            parent_position[axis] + offset[axis] for axis in range(3)
        ]
        reconstructed_rotations[index] = q_normalize(q_multiply(parent_rotation, local_rotation))
        reconstructed_scales[index] = parent_scale * local_scale[0]

    position_errors = []
    rotation_errors = []
    scale_errors = []
    for index in range(count):
        position = reconstructed_positions[index]
        rotation = reconstructed_rotations[index]
        scale = reconstructed_scales[index]
        if position is None or rotation is None or scale is None:
            raise RuntimeError(f"MHR local Rig joint {index} was not reconstructed")
        position_errors.append(math.sqrt(sum(
            (position[axis] - source_positions[index][axis]) ** 2 for axis in range(3)
        )))
        dot = min(1.0, abs(sum(
            rotation[axis] * source_rotations[index][axis] for axis in range(4)
        )))
        rotation_errors.append(2.0 * math.acos(dot))
        scale_errors.append(abs(scale - source_scales[index]))

    max_position_error = max(position_errors, default=0.0)
    max_rotation_error = max(rotation_errors, default=0.0)
    max_scale_error = max(scale_errors, default=0.0)
    tolerances = {
        "position_error_m": 1e-5,
        "rotation_error_rad": 1e-5,
        "scale_error": 1e-5,
    }
    passed = (
        max_position_error <= tolerances["position_error_m"] and
        max_rotation_error <= tolerances["rotation_error_rad"] and
        max_scale_error <= tolerances["scale_error"]
    )
    result = {
        "status": "passed" if passed else "failed",
        "joint_count": count,
        "max_position_error_m": max_position_error,
        "max_rotation_error_rad": max_rotation_error,
        "max_scale_error": max_scale_error,
        "tolerances": tolerances,
    }
    if not passed:
        raise RuntimeError(
            "MHR global/local Rig 往返误差超限：" +
            json.dumps(result, ensure_ascii=False, sort_keys=True)
        )
    return result


def validate_and_localize(global_skeleton: dict[str, Any]) -> dict[str, Any]:
    if global_skeleton.get("space") != "global" or global_skeleton.get("coordinate_units") != "meters":
        raise RuntimeError("MHR 骨架必须是以米为单位的 global 坐标")
    if global_skeleton.get("quaternion_order") != "xyzw" or global_skeleton.get("scale_semantics") != "uniform_multiplicative":
        raise RuntimeError("MHR 骨架四元数或缩放语义不受支持")
    joints = global_skeleton.get("joints")
    count = global_skeleton.get("joint_count")
    if not isinstance(joints, list) or count != len(joints) or count != 127:
        raise RuntimeError(f"预期 127 个 MHR 关节，实际 joint_count={count}")
    names: set[str] = set()
    roots = 0
    positions: list[list[float]] = []
    rotations: list[list[float]] = []
    scales: list[float] = []
    parents: list[int] = []
    for index, joint in enumerate(joints):
        if not isinstance(joint, dict) or joint.get("index") != index:
            raise RuntimeError(f"MHR 关节索引在 {index} 处不连续")
        name = joint.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise RuntimeError(f"MHR 关节名称在 {index} 处为空或重复")
        names.add(name)
        parent = joint.get("parent_index")
        if isinstance(parent, bool) or not isinstance(parent, int) or parent < -1 or parent >= count or parent == index:
            raise RuntimeError(f"MHR 关节 {name} 的父索引无效")
        if parent == -1:
            roots += 1
        position = finite_vector(joint.get("global_position_m"), 3, f"{name}.global_position_m")
        rotation = q_normalize(finite_vector(joint.get("global_rotation_xyzw"), 4, f"{name}.global_rotation_xyzw"))
        scale = joint.get("global_scale")
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale <= 0:
            raise RuntimeError(f"MHR 关节 {name} 的 global_scale 无效")
        positions.append(position)
        rotations.append(rotation)
        scales.append(float(scale))
        parents.append(parent)
    if roots != 1:
        raise RuntimeError(f"MHR 骨架必须恰有一个根节点，实际 {roots} 个")
    # 迭代检查环路与断开的层级。
    for start in range(count):
        seen: set[int] = set()
        cursor = start
        while cursor != -1:
            if cursor in seen:
                raise RuntimeError("MHR 骨架层级存在循环")
            seen.add(cursor)
            cursor = parents[cursor]

    local_joints = []
    for index, joint in enumerate(joints):
        parent = parents[index]
        if parent == -1:
            local_position = positions[index]
            local_rotation = rotations[index]
            local_scale = scales[index]
        else:
            parent_rotation = rotations[parent]
            inverse = [-parent_rotation[0], -parent_rotation[1], -parent_rotation[2], parent_rotation[3]]
            delta = [positions[index][axis] - positions[parent][axis] for axis in range(3)]
            local_position = [v / scales[parent] for v in q_rotate(inverse, delta)]
            local_rotation = q_normalize(q_multiply(inverse, rotations[index]))
            local_scale = scales[index] / scales[parent]
        local_joints.append({
            "name": joint["name"],
            "parentIndex": parent,
            "position": local_position,
            "quaternion": local_rotation,
            "scale": [local_scale, local_scale, local_scale],
        })
    roundtrip = validate_local_rig_roundtrip(
        local_joints, positions, rotations, scales, parents,
    )
    return {"joints": local_joints, "roundtrip_validation": roundtrip}


def validate_metadata_hierarchy(metadata: dict[str, Any], skeleton: dict[str, Any]) -> list[dict[str, Any]]:
    rig = metadata.get("rig_joints")
    if metadata.get("rig_skeleton_available") is not True or metadata.get("rig_joint_count") != 127:
        raise RuntimeError("MHR metadata does not expose the expected 127-joint rig hierarchy")
    if not isinstance(rig, list) or len(rig) != 127:
        raise RuntimeError("MHR metadata rig_joints must contain 127 entries")
    joints = skeleton.get("joints")
    if not isinstance(joints, list) or len(joints) != 127:
        raise RuntimeError("MHR deform skeleton must contain 127 entries")
    normalized = []
    for index, (metadata_joint, deform_joint) in enumerate(zip(rig, joints)):
        if not isinstance(metadata_joint, dict):
            raise RuntimeError(f"MHR metadata joint {index} is invalid")
        expected = {
            "index": index,
            "name": deform_joint.get("name"),
            "parent_index": deform_joint.get("parent_index"),
        }
        for key, value in expected.items():
            if metadata_joint.get(key) != value:
                raise RuntimeError(f"MHR metadata/deform hierarchy mismatch at joint {index}: {key}")
        normalized.append({
            "index": index,
            "name": metadata_joint["name"],
            "parent_index": metadata_joint["parent_index"],
            "parent_name": metadata_joint.get("parent_name"),
            "child_indices": metadata_joint.get("child_indices", []),
            "depth": metadata_joint.get("depth"),
            "subtree_joint_count": metadata_joint.get("subtree_joint_count"),
        })
    return normalized


def write_json(path: Path, value: Any) -> str:
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="导出本机 MHR 127 关节中性姿态与重定向参考数据")
    parser.add_argument("--base-url", default="http://127.0.0.1:8892", help="MHR Runtime 根地址")
    parser.add_argument("--output-dir", required=True, help="输出目录，例如 mdl-accept/mhr-simulation-retarget")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    output = Path(args.output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    metadata = request_json(base + "/api/v1/metadata")
    neutral = request_json(base + "/api/v1/deform", "POST", {
        "identity_coeffs": [0.0] * 45,
        "model_parameters": [0.0] * 204,
        "face_expr_coeffs": [0.0] * 72,
    })
    skeleton = neutral.get("skeleton")
    if not isinstance(skeleton, dict):
        raise RuntimeError("MHR neutral deform 响应缺少 skeleton")
    local_rig = validate_and_localize(skeleton)
    hierarchy = validate_metadata_hierarchy(metadata, skeleton)
    health = request_json(base + "/health")
    if health.get("status") != "ready":
        raise RuntimeError(f"MHR Runtime 未处于 ready 状态：{health.get('status')}")
    timestamp = datetime.now(timezone.utc).isoformat()

    hashes = {
        "metadata.json": write_json(output / "metadata.json", metadata),
        "neutral-deform.json": write_json(output / "neutral-deform.json", neutral),
        "mhr-rest-rig.json": write_json(output / "mhr-rest-rig.json", local_rig),
        "mhr-joint-hierarchy.json": write_json(output / "mhr-joint-hierarchy.json", {"joints": hierarchy}),
    }
    report = {
        "exported_at_utc": timestamp,
        "base_url": base,
        "health": health,
        "joint_count": len(local_rig["joints"]),
        "roundtrip_validation": local_rig["roundtrip_validation"],
        "root_joints": [j["name"] for j in local_rig["joints"] if j["parentIndex"] == -1],
        "files_sha256": hashes,
        "notes": [
            "mhr-rest-rig.json 仅把 MHR neutral deform 的 global 骨架转换为同一 MHR 坐标基下的 local RigSkeleton。",
            "该文件不是其他模拟骨架的映射；不得按索引或近似名称直接建立解剖对应。",
            "metadata.json 与 neutral-deform.json 保留原始接口响应，供独立复核。",
        ],
    }
    write_json(output / "export-report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"导出完成：{output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
