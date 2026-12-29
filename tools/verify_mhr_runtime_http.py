#!/usr/bin/env python3
"""Verify a live MHR Runtime over HTTP using only Python's standard library."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _decode_base64(value: Any, label: str) -> bytes:
    _require(isinstance(value, str) and bool(value), f"{label} must be a non-empty base64 string")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{label} is not valid base64") from exc


def validate_health(payload: dict[str, Any]) -> dict[str, int]:
    _require(isinstance(payload, dict), "Health response must be a JSON object")
    _require(payload.get("status") == "ready" and payload.get("ready") is True,
             f"MHR Runtime is not ready: {payload.get('error', payload.get('status', 'invalid response'))}")
    _require(payload.get("service") == "mhr-runtime", "Unexpected service identity in health response")
    joints, vertices, triangles = (payload.get("joint_count"), payload.get("vertex_count"),
                                   payload.get("triangle_count"))
    _require(joints == 127, f"Expected 127 joints, received {joints!r}")
    _require(isinstance(vertices, int) and not isinstance(vertices, bool) and vertices > 0,
             "Health response has an invalid vertex_count")
    _require(isinstance(triangles, int) and not isinstance(triangles, bool) and triangles > 0,
             "Health response has an invalid triangle_count")
    return {"joint_count": joints, "vertex_count": vertices, "triangle_count": triangles}


def validate_topology(payload: dict[str, Any], expected: dict[str, int]) -> bytes:
    _require(isinstance(payload, dict), "Topology response must be a JSON object")
    _require(payload.get("encoding") == "base64-uint32-little-endian", "Unexpected topology index encoding")
    _require(payload.get("vertex_count") == expected["vertex_count"], "Topology vertex_count differs from /health")
    _require(payload.get("triangle_count") == expected["triangle_count"], "Topology triangle_count differs from /health")
    count = payload.get("index_count")
    _require(count == expected["triangle_count"] * 3, "Topology index_count is not triangle_count × 3")
    raw = _decode_base64(payload.get("indices"), "topology.indices")
    _require(len(raw) == count * 4, "Topology index byte length does not match index_count")
    maximum = max(index for (index,) in struct.iter_unpack("<I", raw))
    _require(maximum < expected["vertex_count"], "Topology contains an out-of-range vertex index")
    return raw


def validate_deform(payload: dict[str, Any], expected: dict[str, int]) -> tuple[bytes, dict[str, Any]]:
    _require(isinstance(payload, dict), "Deform response must be a JSON object")
    _require(payload.get("coordinate_units") == "meters", "Deform geometry is not expressed in meters")
    _require(payload.get("encoding") == "base64-float32-little-endian", "Unexpected deform vertex encoding")
    _require(payload.get("vertex_count") == expected["vertex_count"], "Deform vertex_count differs from /health")
    _require(payload.get("components_per_vertex") == 3, "Expected three coordinates per vertex")
    vertices = _decode_base64(payload.get("vertices"), "deform.vertices")
    _require(len(vertices) == expected["vertex_count"] * 3 * 4,
             "Deform vertex byte length does not match vertex_count")
    for (value,) in struct.iter_unpack("<f", vertices):
        _require(math.isfinite(value), "Deform geometry contains a non-finite coordinate")

    skeleton = payload.get("skeleton")
    _require(isinstance(skeleton, dict), "Deform response has no skeleton object")
    _require(skeleton.get("space") == "global" and skeleton.get("coordinate_units") == "meters",
             "Unexpected skeleton coordinate contract")
    _require(skeleton.get("quaternion_order") == "xyzw", "Unexpected skeleton quaternion order")
    joints = skeleton.get("joints")
    _require(skeleton.get("joint_count") == 127 and isinstance(joints, list) and len(joints) == 127,
             "Expected exactly 127 skeleton joints")
    names: set[str] = set()
    parents: list[int] = []
    roots = 0
    for index, joint in enumerate(joints):
        _require(isinstance(joint, dict) and joint.get("index") == index,
                 f"Skeleton joint index mismatch at position {index}")
        name = joint.get("name")
        _require(isinstance(name, str) and bool(name) and name not in names,
                 f"Skeleton joint name is missing or duplicated at index {index}")
        names.add(name)
        parent = joint.get("parent_index")
        _require(isinstance(parent, int) and not isinstance(parent, bool),
                 f"Skeleton parent index is invalid at joint {index}")
        _require(parent == -1 or 0 <= parent < 127 and parent != index,
                 f"Skeleton parent index is out of range at joint {index}")
        parents.append(parent)
        roots += parent == -1
        position, rotation, scale = (joint.get("global_position_m"),
                                     joint.get("global_rotation_xyzw"), joint.get("global_scale"))
        _require(isinstance(position, list) and len(position) == 3 and
                 all(isinstance(v, (int, float)) and math.isfinite(v) for v in position),
                 f"Skeleton position is invalid at joint {index}")
        _require(isinstance(rotation, list) and len(rotation) == 4 and
                 all(isinstance(v, (int, float)) and math.isfinite(v) for v in rotation),
                 f"Skeleton quaternion is invalid at joint {index}")
        norm = math.sqrt(sum(float(v) * float(v) for v in rotation))
        _require(abs(norm - 1.0) <= 1e-3, f"Skeleton quaternion is not normalized at joint {index}")
        _require(isinstance(scale, (int, float)) and math.isfinite(scale) and scale > 0,
                 f"Skeleton scale is invalid at joint {index}")
    _require(roots == 1, f"Expected one skeleton root, found {roots}")
    for start in range(127):
        seen: set[int] = set()
        current = start
        while current != -1:
            _require(current not in seen, f"Skeleton parent hierarchy contains a cycle at joint {current}")
            seen.add(current)
            current = parents[current]
    return vertices, skeleton


def _request_json(base_url: str, path: str, timeout: float,
                  body: dict[str, Any] | None = None) -> dict[str, Any]:
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{base_url.rstrip('/')}{path}", data=data, headers=headers,
                      method="GET" if data is None else "POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            _require(response.status == 200, f"{path} returned HTTP {response.status}")
            value = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"{path} returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Cannot reach MHR Runtime at {base_url}: {exc.reason}") from exc
    _require(isinstance(value, dict), f"{path} did not return a JSON object")
    return value


def run_acceptance(base_url: str, timeout: float) -> dict[str, Any]:
    dimensions = validate_health(_request_json(base_url, "/health", timeout))
    topology_bytes = validate_topology(_request_json(base_url, "/api/v1/topology", timeout), dimensions)
    neutral = {"identity_coeffs": [0.0] * 45, "model_parameters": [0.0] * 204,
               "face_expr_coeffs": [0.0] * 72}
    vertices, skeleton = validate_deform(_request_json(base_url, "/api/v1/deform", timeout, neutral), dimensions)
    return {
        "result": "passed",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "base_url": base_url.rstrip("/"),
        "scope": "真实服务上的中性参数推理、网格拓扑与骨架数据契约；不验证动作自然度或生物力学真实性",
        **dimensions,
        "index_count": dimensions["triangle_count"] * 3,
        "skeleton_joint_count": len(skeleton["joints"]),
        "vertex_bytes": len(vertices),
        "topology_bytes": len(topology_bytes),
        "vertex_payload_sha256": hashlib.sha256(vertices).hexdigest(),
        "topology_payload_sha256": hashlib.sha256(topology_bytes).hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="对运行中的 MHR Runtime 执行真实 HTTP 推理验收")
    parser.add_argument("--base-url", default="http://127.0.0.1:8892",
                        help="MHR Runtime 根地址（默认：http://127.0.0.1:8892）")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="每个 HTTP 请求的超时秒数（默认：120）")
    parser.add_argument("--json-out", type=Path, help="可选：将通过报告写入指定 JSON 文件")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout 必须大于 0")
    try:
        report = run_acceptance(args.base_url, args.timeout)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"MHR 真实 HTTP 验收失败：{exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
