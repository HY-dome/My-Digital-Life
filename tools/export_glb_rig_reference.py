#!/usr/bin/env python3
"""从 glTF/GLB skin 导出可审查的 RigSkeleton 静止姿态；仅使用 Python 标准库。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

IDENTITY = [
    [1.0, 0.0, 0.0, 0.0],
    [0.0, 1.0, 0.0, 0.0],
    [0.0, 0.0, 1.0, 0.0],
    [0.0, 0.0, 0.0, 1.0],
]


def mat_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[r][k] * b[k][c] for k in range(4)) for c in range(4)] for r in range(4)]


def mat_inverse_affine(m: list[list[float]]) -> list[list[float]]:
    # Invert affine matrix using the inverse of its 3x3 linear block.
    a = [row[:3] for row in m[:3]]
    det = (
        a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
        - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
        + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0])
    )
    if abs(det) < 1e-12:
        raise RuntimeError("GLB 骨骼变换包含不可逆矩阵")
    inv_det = 1.0 / det
    inv = [
        [
            (a[1][1] * a[2][2] - a[1][2] * a[2][1]) * inv_det,
            (a[0][2] * a[2][1] - a[0][1] * a[2][2]) * inv_det,
            (a[0][1] * a[1][2] - a[0][2] * a[1][1]) * inv_det,
        ],
        [
            (a[1][2] * a[2][0] - a[1][0] * a[2][2]) * inv_det,
            (a[0][0] * a[2][2] - a[0][2] * a[2][0]) * inv_det,
            (a[0][2] * a[1][0] - a[0][0] * a[1][2]) * inv_det,
        ],
        [
            (a[1][0] * a[2][1] - a[1][1] * a[2][0]) * inv_det,
            (a[0][1] * a[2][0] - a[0][0] * a[2][1]) * inv_det,
            (a[0][0] * a[1][1] - a[0][1] * a[1][0]) * inv_det,
        ],
    ]
    t = [m[0][3], m[1][3], m[2][3]]
    out = [[0.0] * 4 for _ in range(4)]
    for r in range(3):
        for c in range(3):
            out[r][c] = inv[r][c]
        out[r][3] = -sum(inv[r][c] * t[c] for c in range(3))
    out[3][3] = 1.0
    return out


def quaternion_matrix(q: list[float]) -> list[list[float]]:
    x, y, z, w = q
    norm = math.sqrt(x*x + y*y + z*z + w*w)
    if norm < 1e-12 or not math.isfinite(norm):
        raise RuntimeError("GLB 节点四元数无效")
    x, y, z, w = (v / norm for v in q)
    return [
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w), 0.0],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w), 0.0],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y), 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]


def node_matrix(node: dict[str, Any]) -> list[list[float]]:
    if "matrix" in node:
        values = node["matrix"]
        if not isinstance(values, list) or len(values) != 16:
            raise RuntimeError("GLB 节点 matrix 必须包含 16 个数值")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise RuntimeError("GLB 节点 matrix 包含非有限数值")
        matrix = [[float(values[c*4+r]) for c in range(4)] for r in range(4)]
        if any(abs(matrix[3][axis]) > 1e-8 for axis in range(3)) or abs(matrix[3][3] - 1.0) > 1e-8:
            raise RuntimeError("GLB 节点 matrix 不是有效仿射变换")
        return matrix
    translation = node.get("translation", [0.0, 0.0, 0.0])
    rotation = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    scale = node.get("scale", [1.0, 1.0, 1.0])
    if len(translation) != 3 or len(rotation) != 4 or len(scale) != 3:
        raise RuntimeError("GLB 节点 TRS 维度无效")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in [*translation, *rotation, *scale]):
        raise RuntimeError("GLB 节点 TRS 包含非有限数值")
    if any(v <= 0 for v in scale):
        raise RuntimeError("暂不支持 GLB 骨骼的零或负缩放")
    r = quaternion_matrix([float(v) for v in rotation])
    for row in range(3):
        for col in range(3):
            r[row][col] *= float(scale[col])
    for axis in range(3):
        r[axis][3] = float(translation[axis])
    return r


def decompose_trs(m: list[list[float]], label: str) -> dict[str, list[float]]:
    columns = [[m[r][c] for r in range(3)] for c in range(3)]
    scales = [math.sqrt(sum(v*v for v in col)) for col in columns]
    if any(not math.isfinite(v) or v < 1e-10 for v in scales):
        raise RuntimeError(f"{label} 变换包含零缩放或非有限缩放")
    axes = [[v / scales[i] for v in columns[i]] for i in range(3)]
    if any(abs(sum(axes[i][k] * axes[j][k] for k in range(3))) > 1e-5
           for i in range(3) for j in range(i+1, 3)):
        raise RuntimeError(f"{label} 变换包含剪切，无法无损表示为 RigSkeleton TRS")
    det = (
        axes[0][0] * (axes[1][1]*axes[2][2]-axes[1][2]*axes[2][1])
        - axes[0][1] * (axes[1][0]*axes[2][2]-axes[1][2]*axes[2][0])
        + axes[0][2] * (axes[1][0]*axes[2][1]-axes[1][1]*axes[2][0])
    )
    if det < 0:
        raise RuntimeError(f"{label} 变换包含镜像/负手性缩放")
    r00,r01,r02 = axes[0][0],axes[1][0],axes[2][0]
    r10,r11,r12 = axes[0][1],axes[1][1],axes[2][1]
    r20,r21,r22 = axes[0][2],axes[1][2],axes[2][2]
    trace = r00+r11+r22
    if trace > 0:
        root = math.sqrt(trace+1.0)*2
        q = [(r21-r12)/root, (r02-r20)/root, (r10-r01)/root, 0.25*root]
    elif r00 > r11 and r00 > r22:
        root = math.sqrt(1.0+r00-r11-r22)*2
        q = [0.25*root, (r01+r10)/root, (r02+r20)/root, (r21-r12)/root]
    elif r11 > r22:
        root = math.sqrt(1.0+r11-r00-r22)*2
        q = [(r01+r10)/root, 0.25*root, (r12+r21)/root, (r02-r20)/root]
    else:
        root = math.sqrt(1.0+r22-r00-r11)*2
        q = [(r02+r20)/root, (r12+r21)/root, 0.25*root, (r10-r01)/root]
    qnorm = math.sqrt(sum(v*v for v in q))
    q = [v/qnorm for v in q]
    return {
        "position": [m[0][3], m[1][3], m[2][3]],
        "quaternion": q,
        "scale": scales,
    }


def extract_skin_rig(document: dict[str, Any], skin_index: int = 0) -> dict[str, Any]:
    nodes = document.get("nodes")
    skins = document.get("skins")
    if not isinstance(nodes, list) or not nodes or not isinstance(skins, list) or not skins:
        raise RuntimeError("glTF 必须包含 nodes 和 skins")
    if not isinstance(skin_index, int) or skin_index < 0 or skin_index >= len(skins):
        raise RuntimeError("指定的 skin-index 不存在")
    skin = skins[skin_index]
    joints = skin.get("joints")
    if not isinstance(joints, list) or not joints or len(set(joints)) != len(joints):
        raise RuntimeError("指定 skin 的 joints 必须是非空且不重复的节点索引")
    if any(isinstance(i, bool) or not isinstance(i, int) or i < 0 or i >= len(nodes) for i in joints):
        raise RuntimeError("skin joints 引用了无效节点索引")
    joint_set = set(joints)
    parents: dict[int, int] = {}
    for parent_index, node in enumerate(nodes):
        children = node.get("children", [])
        if not isinstance(children, list):
            raise RuntimeError(f"节点 {parent_index} children 必须是数组")
        for child in children:
            if isinstance(child, bool) or not isinstance(child, int) or child < 0 or child >= len(nodes):
                raise RuntimeError(f"节点 {parent_index} 引用了无效子节点")
            if child in parents:
                raise RuntimeError(f"节点 {child} 被多个父节点引用")
            parents[child] = parent_index

    local_matrices = [node_matrix(node) for node in nodes]
    world_cache: dict[int, list[list[float]]] = {}
    visiting: set[int] = set()

    def world(index: int) -> list[list[float]]:
        if index in world_cache:
            return world_cache[index]
        if index in visiting:
            raise RuntimeError("glTF 节点层级存在循环")
        visiting.add(index)
        parent = parents.get(index)
        result = mat_mul(world(parent), local_matrices[index]) if parent is not None else local_matrices[index]
        visiting.remove(index)
        world_cache[index] = result
        return result

    ordered = list(joints)
    names: set[str] = set()
    result_joints = []
    roots = 0
    for node_index in ordered:
        node = nodes[node_index]
        name = node.get("name") or f"node_{node_index}"
        if not isinstance(name, str) or not name.strip() or name in names:
            raise RuntimeError(f"skin joint 名称为空或重复：{name}")
        names.add(name)
        ancestor = parents.get(node_index)
        while ancestor is not None and ancestor not in joint_set:
            ancestor = parents.get(ancestor)
        parent_rig_index = ordered.index(ancestor) if ancestor is not None else -1
        if parent_rig_index == -1:
            roots += 1
            local = world(node_index)
        else:
            local = mat_mul(mat_inverse_affine(world(ancestor)), world(node_index))
        transform = decompose_trs(local, f"关节 {name}")
        result_joints.append({
            "name": name,
            "parentIndex": parent_rig_index,
            "position": transform["position"],
            "quaternion": transform["quaternion"],
            "scale": transform["scale"],
            "source_node_index": node_index,
            "source_parent_node_index": parents.get(node_index),
        })
    if roots != 1:
        raise RuntimeError(f"RigSkeleton 必须只有一个根关节，当前 skin 有 {roots} 个")
    # Parent indices must precede or follow arbitrarily; validate the final graph.
    for index, joint in enumerate(result_joints):
        parent = joint["parentIndex"]
        if parent < -1 or parent >= len(result_joints) or parent == index:
            raise RuntimeError(f"关节 {joint['name']} 的重定向父索引无效")
    return {
        "joints": [
            {key: joint[key] for key in ("name", "parentIndex", "position", "quaternion", "scale")}
            for joint in result_joints
        ],
        "joint_source": result_joints,
        "skin_name": skin.get("name"),
        "skin_index": skin_index,
        "joint_node_indices": ordered,
    }


def read_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    if len(raw) < 20:
        raise RuntimeError("GLB 文件过短")
    magic, version, total_length = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or version != 2 or total_length != len(raw):
        raise RuntimeError("文件不是有效的 glTF 2.0 GLB")
    chunk_length, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A or chunk_length < 2 or 20 + chunk_length > len(raw):
        raise RuntimeError("GLB 首个 JSON chunk 无效")
    document = json.loads(raw[20:20+chunk_length].decode("utf-8").rstrip(" \t\r\n\0"))
    if not isinstance(document, dict):
        raise RuntimeError("GLB JSON 根节点必须是对象")
    return document, raw


def main() -> int:
    parser = argparse.ArgumentParser(description="从 GLB skin 导出源骨架静止姿态参考")
    parser.add_argument("--input", required=True, help="带骨架的人体 GLB 文件")
    parser.add_argument("--output-dir", required=True, help="输出目录")
    parser.add_argument("--skin-index", type=int, default=0, help="GLB skin 索引，默认 0")
    parser.add_argument("--units", choices=["meters"], default="meters", help="模型单位，当前只接受 meters")
    parser.add_argument("--up-axis", default="+Y", choices=["+Y"], help="模型向上轴")
    parser.add_argument("--forward-axis", default="+Z", choices=["+Z", "-Z", "+X", "-X"], help="模型朝向轴")
    args = parser.parse_args()
    source = Path(args.input).expanduser().resolve()
    if not source.is_file():
        raise RuntimeError(f"找不到 GLB 文件：{source}")
    output = Path(args.output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    document, raw = read_glb(source)
    rig = extract_skin_rig(document, args.skin_index)
    rig_payload = {"joints": rig["joints"]}
    rig_bytes = (json.dumps(rig_payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    (output / "source-rest-rig.json").write_bytes(rig_bytes)
    report = {
        "source_file": str(source),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "skin_index": rig["skin_index"],
        "skin_name": rig["skin_name"],
        "joint_count": len(rig["joints"]),
        "root_joints": [j["name"] for j in rig["joint_source"] if j["parentIndex"] == -1],
        "units": args.units,
        "up_axis": args.up_axis,
        "forward_axis": args.forward_axis,
        "joint_source": rig["joint_source"],
        "notes": [
            "该导出只表示 GLB skin 的静止节点变换，不代表已验证的医学解剖语义。",
            "非骨骼中间节点的变换已折叠到最近的 skin joint 层级。",
            "检测到剪切、镜像缩放、多根骨架或循环时会拒绝导出，不进行有损近似。",
            "模型实际坐标轴和单位必须依据资产来源说明核验，命令行参数不是自动测量结果。",
        ],
        "rig_sha256": hashlib.sha256(rig_bytes).hexdigest(),
    }
    (output / "source-rig-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"导出完成：{output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
