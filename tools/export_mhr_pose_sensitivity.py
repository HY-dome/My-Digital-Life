#!/usr/bin/env python3
"""对真实 MHR Runtime 执行 204 维姿态参数单变量有限差分实验。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPECTED_MODEL_FAMILY = "MHR v1.2.2"
EXPECTED_PARAMETER_COUNT = 204
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RuntimeError(f"{label} 必须是有限数值")
    result = float(value)
    if not math.isfinite(result):
        raise RuntimeError(f"{label} 必须是有限数值")
    return result


def validate_metadata(metadata: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(metadata, dict) or metadata.get("pose_metadata_available") is not True:
        raise RuntimeError("MHR Runtime 尚未提供真实模型姿态元数据")
    if metadata.get("model_family") != EXPECTED_MODEL_FAMILY:
        raise RuntimeError(f"仅支持 {EXPECTED_MODEL_FAMILY}，实际为 {metadata.get('model_family')!r}")
    parameters = metadata.get("pose_parameters")
    if not isinstance(parameters, list) or len(parameters) != EXPECTED_PARAMETER_COUNT:
        raise RuntimeError("Runtime 必须提供完整的 204 项姿态参数元数据")
    names: set[str] = set()
    for index, parameter in enumerate(parameters):
        raw_index = parameter.get("index") if isinstance(parameter, dict) else None
        if isinstance(raw_index, bool) or not isinstance(raw_index, int) or raw_index != index:
            raise RuntimeError(f"姿态参数元数据索引或结构无效：{index}")
        name = parameter.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise RuntimeError(f"姿态参数 {index} 名称为空或重复")
        names.add(name)
        bounded = parameter.get("bounded")
        if not isinstance(bounded, bool):
            raise RuntimeError(f"姿态参数 {name} 缺少有效 bounded 标记")
        lower, upper = parameter.get("min"), parameter.get("max")
        if bounded:
            lower = _finite_number(lower, f"{name}.min")
            upper = _finite_number(upper, f"{name}.max")
            if lower > upper:
                raise RuntimeError(f"姿态参数 {name} 的资产边界顺序错误")
        elif lower is not None or upper is not None:
            raise RuntimeError(f"未设边界的参数 {name} 不得提供 min/max")
    return parameters


def request_json(url: str, payload: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise RuntimeError(f"Runtime 响应超过 {MAX_RESPONSE_BYTES} 字节上限")
            result = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:1000]}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"Runtime 请求失败：{exc}") from exc
    if not isinstance(result, dict):
        raise RuntimeError("Runtime 返回值不是 JSON 对象")
    return result


def build_neutral_baseline(metadata: dict[str, Any]) -> dict[str, list[float]]:
    parameters = validate_metadata(metadata)
    pose: list[float] = []
    for index, parameter in enumerate(parameters):
        value = 0.0
        if parameter.get("bounded"):
            lower, upper = parameter.get("min"), parameter.get("max")
            lower = _finite_number(lower, f"姿态参数 {index}.min")
            upper = _finite_number(upper, f"姿态参数 {index}.max")
            if lower > upper:
                raise RuntimeError(f"有界参数 {index} 的 min/max 无效")
            value = min(max(value, float(lower)), float(upper))
        pose.append(float(value))
    return {
        "identity_coeffs": [0.0] * 45,
        "model_parameters": pose,
        "face_expr_coeffs": [0.0] * 72,
    }


def choose_delta(parameter: dict[str, Any], baseline: float, maximum: float) -> float | None:
    maximum = _finite_number(maximum, "maximum_delta")
    baseline = _finite_number(baseline, "baseline")
    if not 0.0 < maximum < 1.0:
        raise RuntimeError("maximum_delta 必须大于 0 且小于 1")
    if not parameter.get("bounded"):
        return None
    lower = _finite_number(parameter.get("min"), "asset_min")
    upper = _finite_number(parameter.get("max"), "asset_max")
    if lower > upper or baseline < lower or baseline > upper:
        raise RuntimeError("基线值超出有效资产边界")
    positive_room = max(0.0, upper - baseline)
    negative_room = max(0.0, baseline - lower)
    direction = 1.0 if positive_room >= negative_room else -1.0
    room = max(positive_room, negative_room)
    magnitude = min(maximum, room * 0.5)
    if magnitude < 1e-8:
        return None
    return direction * magnitude


def validate_sensitivity_response(
    response: dict[str, Any],
    parameter: dict[str, Any],
    baseline_value: float,
    delta: float,
) -> dict[str, Any]:
    if not isinstance(response, dict):
        raise RuntimeError("Runtime 灵敏度响应必须是 JSON 对象")
    if response.get("model_family") != EXPECTED_MODEL_FAMILY:
        raise RuntimeError("Runtime 返回的模型版本不匹配")
    if response.get("experiment") != "single_parameter_finite_difference":
        raise RuntimeError("Runtime 返回的实验类型不匹配")
    if response.get("verification") != "model_response_only_not_anatomical_validation":
        raise RuntimeError("Runtime 返回的验证等级不符合预期")
    reported = response.get("parameter")
    metrics = response.get("response")
    if not isinstance(reported, dict) or not isinstance(metrics, dict):
        raise RuntimeError("Runtime 灵敏度响应缺少 parameter 或 response 对象")
    if reported.get("index") != parameter["index"] or reported.get("name") != parameter["name"]:
        raise RuntimeError("Runtime 返回了错误的参数索引或名称")
    for field, expected in (
        ("baseline_value", baseline_value),
        ("delta", delta),
        ("perturbed_value", baseline_value + delta),
        ("asset_min", parameter["min"]),
        ("asset_max", parameter["max"]),
    ):
        actual = _finite_number(reported.get(field), f"parameter.{field}")
        if abs(actual - expected) > max(1e-8, abs(expected) * 1e-7):
            raise RuntimeError(f"Runtime 返回的 {field} 与请求实验不一致")
    changed_count = metrics.get("changed_joint_count")
    joint_deltas = metrics.get("joint_deltas")
    if isinstance(changed_count, bool) or not isinstance(changed_count, int) or not 0 <= changed_count <= 127:
        raise RuntimeError("changed_joint_count 必须是 0 至 127 的整数")
    if not isinstance(joint_deltas, list) or len(joint_deltas) != changed_count:
        raise RuntimeError("关节响应数量与 changed_joint_count 不一致")
    joint_indices: set[int] = set()
    joint_names: set[str] = set()
    for joint in joint_deltas:
        if not isinstance(joint, dict):
            raise RuntimeError("关节响应条目必须是对象")
        index = joint.get("joint_index")
        name = joint.get("joint_name")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < 127:
            raise RuntimeError("关节响应索引必须位于 0 至 126")
        if not isinstance(name, str) or not name.strip() or index in joint_indices or name in joint_names:
            raise RuntimeError("关节响应名称为空或索引/名称重复")
        joint_indices.add(index)
        joint_names.add(name)
        translation = joint.get("translation_delta_m")
        translation_per_unit = joint.get("translation_delta_m_per_parameter_unit")
        if not isinstance(translation, list) or len(translation) != 3:
            raise RuntimeError("关节平移响应必须包含 XYZ 三个分量")
        if not isinstance(translation_per_unit, list) or len(translation_per_unit) != 3:
            raise RuntimeError("关节单位参数平移响应必须包含 XYZ 三个分量")
        for axis, value in enumerate(translation):
            _finite_number(value, f"joint[{index}].translation_delta_m[{axis}]")
        for axis, value in enumerate(translation_per_unit):
            _finite_number(value, f"joint[{index}].translation_delta_m_per_parameter_unit[{axis}]")
        for field in ("rotation_delta_degrees", "scale_delta",
                      "rotation_delta_degrees_per_parameter_unit", "scale_delta_per_parameter_unit"):
            _finite_number(joint.get(field), f"joint[{index}].{field}")
        if joint["rotation_delta_degrees"] < 0:
            raise RuntimeError("关节旋转差值不能为负数")
    vertex_count = metrics.get("vertex_count")
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, int) or vertex_count < 1:
        raise RuntimeError("vertex_count 必须是正整数")
    rms = _finite_number(metrics.get("vertex_displacement_rms_m"), "vertex_displacement_rms_m")
    maximum = _finite_number(metrics.get("vertex_displacement_max_m"), "vertex_displacement_max_m")
    _finite_number(metrics.get("vertex_displacement_rms_m_per_parameter_unit"), "vertex_displacement_rms_m_per_parameter_unit")
    _finite_number(metrics.get("vertex_displacement_max_m_per_parameter_unit"), "vertex_displacement_max_m_per_parameter_unit")
    if min(rms, maximum) < 0 or rms > maximum + 1e-9:
        raise RuntimeError("网格位移指标无效或相互矛盾")
    limitations = response.get("limitations")
    if not isinstance(limitations, list) or not all(isinstance(item, str) for item in limitations):
        raise RuntimeError("Runtime limitations 必须是字符串数组")
    return response


def run_sweep(
    base_url: str,
    metadata: dict[str, Any],
    timeout: float = 120.0,
    maximum_delta: float = 0.05,
    parameter_indices: list[int] | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    parameters = validate_metadata(metadata)
    if not math.isfinite(timeout) or timeout <= 0:
        raise RuntimeError("timeout 必须是正有限数值")
    if not math.isfinite(maximum_delta) or not 0.0 < maximum_delta < 1.0:
        raise RuntimeError("maximum_delta 必须大于 0 且小于 1")
    if parameter_indices is not None:
        if not parameter_indices or any(
            isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < EXPECTED_PARAMETER_COUNT
            for index in parameter_indices
        ):
            raise RuntimeError("parameter_indices 必须是 0 至 203 之间的非空整数列表")
        selected = [parameters[index] for index in dict.fromkeys(parameter_indices)]
    else:
        selected = parameters
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise RuntimeError("limit 必须是正整数")
        selected = selected[:limit]
    baseline = build_neutral_baseline(metadata)
    results: list[dict[str, Any]] = []
    for parameter in selected:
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
            validate_sensitivity_response(response, parameter, value, delta)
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
        "asset_metadata_sha256": hashlib.sha256(
            json.dumps(metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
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
    parser.add_argument("--limit", type=int, help="仅扫描前 N 个参数，用于小规模连通性试跑")
    parser.add_argument("--parameter-index", type=int, action="append", dest="parameter_indices",
                        help="只扫描指定参数索引；可重复传入，范围 0 至 203")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout 必须是正有限数值")
    if not math.isfinite(args.max_delta) or not 0.0 < args.max_delta < 1.0:
        parser.error("--max-delta 必须大于 0 且小于 1")
    health = request_json(args.base_url.rstrip("/") + "/health", None, args.timeout)
    if health.get("status") != "ready":
        raise SystemExit(f"MHR Runtime 尚未 ready：{health.get('status')}")
    metadata = request_json(args.base_url.rstrip("/") + "/api/v1/metadata", None, args.timeout)
    report = run_sweep(
        args.base_url, metadata, args.timeout, args.max_delta,
        parameter_indices=args.parameter_indices, limit=args.limit,
    )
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
