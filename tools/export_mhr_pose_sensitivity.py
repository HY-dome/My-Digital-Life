#!/usr/bin/env python3
"""对真实 MHR Runtime 执行 204 维姿态参数单变量有限差分实验。"""
from __future__ import annotations

import argparse
import csv
import json
import math
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def request_json(url: str, payload: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:1000]}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Runtime 请求失败：{exc}") from exc
    if not isinstance(result, dict):
        raise RuntimeError("Runtime 返回值不是 JSON 对象")
    return result


def build_neutral_baseline(metadata: dict[str, Any]) -> dict[str, list[float]]:
    parameters = metadata.get("pose_parameters")
    if not isinstance(parameters, list) or len(parameters) != 204:
        raise RuntimeError("Runtime 必须提供完整的 204 项姿态参数元数据")
    pose: list[float] = []
    for index, parameter in enumerate(parameters):
        if not isinstance(parameter, dict) or parameter.get("index") != index:
            raise RuntimeError(f"姿态参数元数据索引不连续：{index}")
        value = 0.0
        if parameter.get("bounded"):
            lower, upper = parameter.get("min"), parameter.get("max")
            if not isinstance(lower, (int, float)) or not isinstance(upper, (int, float)):
                raise RuntimeError(f"有界参数 {index} 缺少有效 min/max")
            if not math.isfinite(float(lower)) or not math.isfinite(float(upper)) or lower > upper:
                raise RuntimeError(f"有界参数 {index} 的 min/max 无效")
            value = min(max(value, float(lower)), float(upper))
        pose.append(float(value))
    return {
        "identity_coeffs": [0.0] * 45,
        "model_parameters": pose,
        "face_expr_coeffs": [0.0] * 72,
    }


def choose_delta(parameter: dict[str, Any], baseline: float, maximum: float) -> float | None:
    if not parameter.get("bounded"):
        return None
    lower, upper = float(parameter["min"]), float(parameter["max"])
    positive_room = max(0.0, upper - baseline)
    negative_room = max(0.0, baseline - lower)
    direction = 1.0 if positive_room >= negative_room else -1.0
    room = max(positive_room, negative_room)
    magnitude = min(maximum, room * 0.5)
    if magnitude < 1e-8:
        return None
    return direction * magnitude


def run_sweep(
    base_url: str,
    metadata: dict[str, Any],
    timeout: float = 120.0,
    maximum_delta: float = 0.05,
) -> dict[str, Any]:
    baseline = build_neutral_baseline(metadata)
    results: list[dict[str, Any]] = []
    for parameter in metadata["pose_parameters"]:
        index = int(parameter["index"])
        value = baseline["model_parameters"][index]
        delta = choose_delta(parameter, value, maximum_delta)
        if delta is None:
            results.append({
                "parameter_index": index,
                "parameter_name": parameter["name"],
                "status": "skipped",
                "reason": "参数没有可用的资产边界，或可扰动区间小于数值稳定阈值",
                "baseline_value": value,
            })
            continue
        pose = list(baseline["model_parameters"])
        pose[index] = value
        payload = {
            "baseline": {
                "identity_coeffs": baseline["identity_coeffs"],
                "model_parameters": pose,
                "face_expr_coeffs": baseline["face_expr_coeffs"],
            },
            "parameter_index": index,
            "delta": delta,
        }
        try:
            response = request_json(base_url.rstrip("/") + "/api/v1/pose-sensitivity", payload, timeout)
            if response.get("verification") != "model_response_only_not_anatomical_validation":
                raise RuntimeError("Runtime 返回的验证等级不符合预期")
            if response.get("parameter", {}).get("index") != index:
                raise RuntimeError("Runtime 返回了错误的参数索引")
            results.append({
                "parameter_index": index,
                "parameter_name": parameter["name"],
                "status": "passed",
                "baseline_value": value,
                "delta": delta,
                "response": response,
            })
        except RuntimeError as exc:
            results.append({
                "parameter_index": index,
                "parameter_name": parameter["name"],
                "status": "failed",
                "baseline_value": value,
                "delta": delta,
                "error": str(exc),
            })
    statuses = [item["status"] for item in results]
    return {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "runtime": base_url.rstrip("/"),
        "model_family": metadata.get("model_family"),
        "experiment": "204_pose_parameter_single_variable_finite_difference",
        "baseline_policy": "identity_zero_pose_zero_clamped_to_asset_bounds_expression_zero",
        "maximum_absolute_delta": maximum_delta,
        "verification_level": "model_response_only_not_anatomical_validation",
        "summary": {
            "parameter_count": len(results),
            "passed": statuses.count("passed"),
            "skipped": statuses.count("skipped"),
            "failed": statuses.count("failed"),
        },
        "results": results,
        "limitations": [
            "结果来自真实 Runtime 的模型输出有限差分，不是人体生物力学测量。",
            "参数影响关系不等同于肌肉作用、解剖因果或医学关节活动范围。",
            "基线是零参数并按资产边界裁剪，不保证是每个用户或身份的自然姿态。",
            "没有资产声明边界的参数不会被自动扰动。",
            "单参数扰动不能证明多参数动作组合的正确性、平衡、接触或安全性。",
        ],
    }


def write_reports(report: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "MHR姿态参数敏感性报告.json"
    csv_path = output_dir / "MHR姿态参数敏感性汇总.csv"
    temporary = json_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(json_path)
    columns = [
        "parameter_index", "parameter_name", "status", "baseline_value", "delta",
        "changed_joint_count", "changed_joint_names",
        "affected_joint_metadata", "joint_deltas",
        "max_translation_delta_m", "max_rotation_delta_degrees", "max_scale_delta",
        "vertex_count", "vertex_displacement_rms_m",
        "vertex_displacement_max_m", "error",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for item in report["results"]:
            response = item.get("response", {})
            parameter = response.get("parameter", {})
            metrics = response.get("response", {})
            joint_deltas = metrics.get("joint_deltas", [])
            translation_magnitudes = [
                math.sqrt(sum(float(axis) ** 2 for axis in joint.get("translation_delta_m", [])))
                for joint in joint_deltas
            ]
            rotation_deltas = [
                float(joint.get("rotation_delta_degrees", 0.0)) for joint in joint_deltas
            ]
            scale_deltas = [
                abs(float(joint.get("scale_delta", 0.0))) for joint in joint_deltas
            ]
            writer.writerow({
                "parameter_index": item["parameter_index"],
                "parameter_name": item["parameter_name"],
                "status": item["status"],
                "baseline_value": item.get("baseline_value"),
                "delta": item.get("delta"),
                "changed_joint_count": metrics.get("changed_joint_count"),
                "changed_joint_names": json.dumps(
                    [joint.get("joint_name") for joint in joint_deltas], ensure_ascii=False
                ),
                "affected_joint_metadata": json.dumps(
                    parameter.get("affected_joint_metadata", []), ensure_ascii=False
                ),
                "joint_deltas": json.dumps(joint_deltas, ensure_ascii=False),
                "max_translation_delta_m": max(translation_magnitudes, default=0.0),
                "max_rotation_delta_degrees": max(rotation_deltas, default=0.0),
                "max_scale_delta": max(scale_deltas, default=0.0),
                "vertex_count": metrics.get("vertex_count"),
                "vertex_displacement_rms_m": metrics.get("vertex_displacement_rms_m"),
                "vertex_displacement_max_m": metrics.get("vertex_displacement_max_m"),
                "error": item.get("error", item.get("reason", "")),
            })
    return json_path, csv_path


def main() -> int:
    parser = argparse.ArgumentParser(description="导出真实 MHR 204 维姿态参数敏感性报告")
    parser.add_argument("--base-url", default="http://127.0.0.1:8892")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("../My-Digital-Life-本地全面验收交付/MHR姿态参数敏感性"),
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--max-delta", type=float, default=0.05)
    args = parser.parse_args()
    if not 0.0 < args.max_delta < 1.0:
        parser.error("--max-delta 必须大于 0 且小于 1")
    health = request_json(args.base_url.rstrip("/") + "/health", None, args.timeout)
    if health.get("status") != "ready":
        raise SystemExit(f"MHR Runtime 尚未 ready：{health.get('status')}")
    metadata = request_json(args.base_url.rstrip("/") + "/api/v1/metadata", None, args.timeout)
    report = run_sweep(args.base_url, metadata, args.timeout, args.max_delta)
    json_path, csv_path = write_reports(report, args.output_dir)
    print(json.dumps({
        "summary": report["summary"],
        "json_report": str(json_path.resolve()),
        "csv_report": str(csv_path.resolve()),
        "verification_level": report["verification_level"],
    }, ensure_ascii=False, indent=2))
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
