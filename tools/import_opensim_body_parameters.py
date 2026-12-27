#!/usr/bin/env python3
"""将 AddBiomechanics/OpenSim .osim 刚体质量属性导出为待审核的人体参数档案。

只读取 OpenSim Body 的质量、局部质心和质心处惯性张量；不推断关节映射、
解剖侧别或人体群体代表性。输出状态始终为 candidate。
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


INERTIA_TAGS = ("inertia_xx", "inertia_yy", "inertia_zz",
                "inertia_xy", "inertia_xz", "inertia_yz")


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def direct_child(element: ET.Element, name: str) -> ET.Element | None:
    return next((child for child in list(element) if local_name(child.tag) == name), None)


def scalar_text(element: ET.Element, name: str, label: str) -> float:
    child = direct_child(element, name)
    if child is None or child.text is None:
        raise ValueError(f"{label} 缺少 <{name}>")
    try:
        value = float(child.text.strip())
    except ValueError as exc:
        raise ValueError(f"{label} 的 <{name}> 不是数值") from exc
    if not math.isfinite(value):
        raise ValueError(f"{label} 的 <{name}> 不是有限数值")
    return value


def vector_text(element: ET.Element, name: str, label: str) -> list[float]:
    child = direct_child(element, name)
    if child is None or child.text is None:
        raise ValueError(f"{label} 缺少 <{name}>")
    try:
        values = [float(token) for token in child.text.split()]
    except ValueError as exc:
        raise ValueError(f"{label} 的 <{name}> 包含非数值") from exc
    if len(values) != 3 or not all(math.isfinite(value) for value in values):
        raise ValueError(f"{label} 的 <{name}> 必须是三个有限数值")
    return values


def inertia_values(body: ET.Element, label: str) -> list[float]:
    vector = direct_child(body, "inertia")
    if vector is not None:
        if vector.text is None:
            raise ValueError(f"{label} 的 <inertia> 为空")
        try:
            values = [float(token) for token in vector.text.split()]
        except ValueError as exc:
            raise ValueError(f"{label} 的 <inertia> 包含非数值") from exc
        if len(values) != 6 or not all(math.isfinite(value) for value in values):
            raise ValueError(f"{label} 的 <inertia> 必须按 OpenSim 顺序提供六个有限数值")
        if any(direct_child(body, tag) is not None for tag in INERTIA_TAGS):
            raise ValueError(f"{label} 同时提供了 <inertia> 和分量标签，拒绝有歧义的输入")
        return values
    return [scalar_text(body, tag, label) for tag in INERTIA_TAGS]


def principal_moments(values: list[float]) -> tuple[float, float, float]:
    xx, yy, zz, xy, xz, yz = values
    off = xy * xy + xz * xz + yz * yz
    if off < 1e-30:
        return tuple(sorted((xx, yy, zz)))
    mean = (xx + yy + zz) / 3.0
    p = math.sqrt(((xx - mean) ** 2 + (yy - mean) ** 2 +
                   (zz - mean) ** 2 + 2.0 * off) / 6.0)
    if p <= 0 or not math.isfinite(p):
        return (mean, mean, mean)
    a, b, c = (xx - mean) / p, (yy - mean) / p, (zz - mean) / p
    d, e, f = xy / p, xz / p, yz / p
    determinant = a * (b * c - f * f) - d * (d * c - e * f) + e * (d * f - e * b)
    phi = math.acos(max(-1.0, min(1.0, determinant / 2.0))) / 3.0
    first = mean + 2.0 * p * math.cos(phi)
    third = mean + 2.0 * p * math.cos(phi + 2.0 * math.pi / 3.0)
    second = xx + yy + zz - first - third
    return tuple(sorted((first, second, third)))


def validate_inertia(values: list[float], label: str) -> None:
    xx, yy, zz, xy, xz, yz = values
    scale = max(abs(value) for value in values)
    tolerance = max(scale ** 3 * 1e-12, 1e-300)
    minor2 = xx * yy - xy * xy
    determinant = (xx * (yy * zz - yz * yz) -
                   xy * (xy * zz - xz * yz) +
                   xz * (xy * yz - xz * yy))
    if xx <= scale * 1e-12 or minor2 <= scale ** 2 * 1e-12 or determinant <= tolerance:
        raise ValueError(f"{label} 的惯性张量不是正定矩阵")
    smallest, middle, largest = principal_moments(values)
    if smallest + middle + 1e-9 < largest:
        raise ValueError(f"{label} 的主惯性矩不满足刚体三角不等式")


def parse_opensim_bodies(model_path: Path) -> list[dict[str, Any]]:
    try:
        root = ET.parse(model_path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"无法读取 OpenSim 模型 XML：{exc}") from exc
    body_sets = [element for element in root.iter() if local_name(element.tag) == "BodySet"]
    if len(body_sets) != 1:
        raise ValueError(f"模型必须且只能包含一个 BodySet，实际 {len(body_sets)} 个")
    objects = direct_child(body_sets[0], "objects")
    if objects is None:
        raise ValueError("OpenSim BodySet 缺少 objects 容器")
    body_elements = [child for child in list(objects) if local_name(child.tag) == "Body"]
    if not body_elements:
        raise ValueError("OpenSim BodySet 中没有 Body")
    segments: list[dict[str, Any]] = []
    seen: set[str] = set()
    for body in body_elements:
        name = body.attrib.get("name", "").strip()
        if not name or name in seen:
            raise ValueError("OpenSim Body 名称为空或重复")
        seen.add(name)
        label = f"OpenSim Body '{name}'"
        mass = scalar_text(body, "mass", label)
        if mass == 0 and name.lower() == "ground":
            continue
        if mass <= 0 or mass > 1000:
            raise ValueError(f"{label} 质量必须大于 0 且不超过 1000 kg")
        center = vector_text(body, "mass_center", label)
        inertia = inertia_values(body, label)
        validate_inertia(inertia, label)
        segments.append({
            "segment_id": name,
            "anatomical_label": name,
            "laterality": "unspecified",
            "mass_kg": mass,
            "center_of_mass_local_m": {
                "x": center[0], "y": center[1], "z": center[2]
            },
            "segment_frame_id": f"opensim-body:{name}",
            "inertia_tensor_com_local_kg_m2": {
                "xx": inertia[0], "yy": inertia[1], "zz": inertia[2],
                "xy": inertia[3], "xz": inertia[4], "yz": inertia[5]
            },
            "review_status": "candidate",
            "reviewer": None,
            "source_locator": name
        })
    if not segments:
        raise ValueError("模型没有可导入的非地面刚体")
    return segments


def optional_text(element: ET.Element, name: str) -> str | None:
    child = direct_child(element, name)
    if child is None or child.text is None:
        return None
    value = child.text.strip()
    return value or None


def parse_coordinate_scalar(raw: str | None, field: str) -> tuple[float | None, str | None]:
    if raw is None:
        return None, None
    try:
        value = float(raw)
    except ValueError:
        return None, f"{field} 不是数值"
    if not math.isfinite(value):
        return None, f"{field} 不是有限数值"
    return value, None


def parse_coordinate_range(raw: str | None) -> tuple[list[float] | None, str | None]:
    if raw is None:
        return None, None
    try:
        values = [float(token) for token in raw.split()]
    except ValueError:
        return None, "range 包含非数值"
    if len(values) != 2 or not all(math.isfinite(value) for value in values):
        return None, "range 必须包含两个有限数值"
    if values[0] > values[1]:
        return None, "range 下限大于上限"
    return values, None


def validate_spatial_transform_layout(axes: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit named SpatialTransform axes without inventing missing axes."""
    expected = ["rotation1", "rotation2", "rotation3",
                "translation1", "translation2", "translation3"]
    names = [axis.get("name") for axis in axes]
    issues: list[dict[str, str]] = []
    default_vectors = {
        "rotation1": [1.0, 0.0, 0.0], "rotation2": [0.0, 1.0, 0.0],
        "rotation3": [0.0, 0.0, 1.0], "translation1": [1.0, 0.0, 0.0],
        "translation2": [0.0, 1.0, 0.0], "translation3": [0.0, 0.0, 1.0],
    }
    defaulted_axes = []
    for name in expected:
        count = names.count(name)
        if count == 0:
            defaulted_axes.append({
                "name": name, "axis": default_vectors[name],
                "function": {"type": "Constant", "value": 0.0},
                "origin": "opensim_constructor_default",
            })
        elif count > 1:
            issues.append({"severity": "error", "code": "spatial_axis_duplicate",
                           "axis": name, "detail": f"TransformAxis {name} 重复 {count} 次"})
    for axis in axes:
        name = axis.get("name")
        if name not in expected:
            issues.append({"severity": "warning", "code": "spatial_axis_unrecognized",
                           "axis": str(name), "detail": f"未识别的 TransformAxis 名称：{name}"})
        raw = axis.get("axis_raw")
        if raw is None:
            continue
        try:
            vector = [float(token) for token in raw.split()]
        except ValueError:
            vector = []
        if len(vector) != 3 or not all(math.isfinite(value) for value in vector):
            issues.append({"severity": "error", "code": "spatial_axis_invalid_vector",
                           "axis": str(name), "detail": "axis 必须包含三个有限数值"})
            continue
        norm = math.sqrt(sum(value * value for value in vector))
        if abs(norm - 1.0) > 1e-6:
            issues.append({"severity": "error", "code": "spatial_axis_non_unit_vector",
                           "axis": str(name), "detail": f"axis 长度为 {norm:.9g}，必须为单位向量"})
    return {
        "expected_axis_order": expected,
        "actual_axis_order": names,
        "defaulted_axes": defaulted_axes,
        "effective_axis_order": expected,
        "status": "errors" if any(item["severity"] == "error" for item in issues) else
                  "warnings" if issues else "passed",
        "issues": issues,
        "execution": "static_layout_audit_only",
        "transform_composition": "not_implemented",
    }


def validate_coordinate_state(coordinate: dict[str, Any], value: float) -> dict[str, Any]:
    """Validate a proposed coordinate value without silently clamping or changing it."""
    numeric_value = float(value)
    if not math.isfinite(numeric_value):
        raise ValueError("Coordinate 值必须是有限数值")
    if coordinate.get("locked") is True:
        default_value = coordinate.get("default_value")
        if default_value is None:
            raise ValueError("锁定 Coordinate 缺少可验证的 default_value")
        if not math.isclose(numeric_value, float(default_value), rel_tol=0.0, abs_tol=1e-9):
            raise ValueError("锁定 Coordinate 不允许偏离 default_value")
    coordinate_range = coordinate.get("range")
    if coordinate.get("clamped") is True:
        if not isinstance(coordinate_range, list) or len(coordinate_range) != 2:
            raise ValueError("clamped Coordinate 缺少有效 range")
        lower, upper = coordinate_range
        if numeric_value < lower or numeric_value > upper:
            raise ValueError("Coordinate 值超出 clamped range；不会自动截断")
    return {
        "value": numeric_value,
        "range_enforced": coordinate.get("clamped") is True,
        "locked": coordinate.get("locked") is True,
        "execution": "validated_without_clamping",
    }


def parse_coordinate_boolean(raw: str | None, field: str) -> tuple[bool | None, str | None]:
    if raw is None:
        return None, None
    normalized = raw.strip().lower()
    if normalized in ("true", "1"):
        return True, None
    if normalized in ("false", "0"):
        return False, None
    return None, f"{field} 必须是 true/false 或 1/0"


def parse_function_definition(function_node: ET.Element | None) -> dict[str, Any] | None:
    """Parse a deliberately small, explicit subset of OpenSim scalar functions."""
    if function_node is None:
        return None
    function_type = local_name(function_node.tag)
    if function_type == "LinearFunction":
        raw = optional_text(function_node, "coefficients")
        if raw is None:
            raise ValueError("LinearFunction 缺少 coefficients")
        try:
            coefficients = [float(token) for token in raw.split()]
        except ValueError as exc:
            raise ValueError("LinearFunction coefficients 包含非数值") from exc
        if len(coefficients) != 2 or not all(math.isfinite(value) for value in coefficients):
            raise ValueError("LinearFunction coefficients 必须是两个有限数值（斜率、截距）")
        return {"type": function_type, "coefficients": coefficients,
                "coefficient_order": ["slope", "intercept"], "evaluator_status": "supported"}
    if function_type == "Constant":
        raw = optional_text(function_node, "value")
        if raw is None:
            raise ValueError("Constant 缺少 value")
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError("Constant value 不是数值") from exc
        if not math.isfinite(value):
            raise ValueError("Constant value 不是有限数值")
        return {"type": function_type, "value": value, "evaluator_status": "supported"}
    if function_type == "PolynomialFunction":
        raw = optional_text(function_node, "coefficients")
        if raw is None:
            raise ValueError("PolynomialFunction 缺少 coefficients")
        try:
            coefficients = [float(token) for token in raw.split()]
        except ValueError as exc:
            raise ValueError("PolynomialFunction coefficients 包含非数值") from exc
        if not coefficients or not all(math.isfinite(value) for value in coefficients):
            raise ValueError("PolynomialFunction coefficients 必须是非空有限数值序列")
        return {
            "type": function_type,
            "coefficients": coefficients,
            "coefficient_order": "descending_power",
            "evaluator_status": "supported",
        }
    if function_type == "MultivariatePolynomialFunction":
        raw_coefficients = optional_text(function_node, "coefficients")
        raw_dimension = optional_text(function_node, "dimension")
        raw_order = optional_text(function_node, "order")
        if raw_coefficients is None or raw_dimension is None or raw_order is None:
            raise ValueError("MultivariatePolynomialFunction 缺少 coefficients、dimension 或 order")
        try:
            coefficients = [float(token) for token in raw_coefficients.split()]
            dimension = int(raw_dimension)
            order = int(raw_order)
        except ValueError as exc:
            raise ValueError("MultivariatePolynomialFunction 参数包含非法数值") from exc
        if dimension < 1 or order < 0:
            raise ValueError("MultivariatePolynomialFunction dimension 必须为正数，order 不能为负数")
        if not coefficients or not all(math.isfinite(value) for value in coefficients):
            raise ValueError("MultivariatePolynomialFunction coefficients 必须是非空有限数值")
        expected_count = math.comb(dimension + order, order)
        if len(coefficients) != expected_count:
            raise ValueError(
                f"MultivariatePolynomialFunction 系数数量错误：需要 {expected_count}，实际 {len(coefficients)}"
            )
        exponent_vectors: list[list[int]] = []

        def generate_exponents(prefix: list[int], remaining_dimension: int) -> None:
            if remaining_dimension == 0:
                exponent_vectors.append(prefix[:])
                return
            for exponent in range(order + 1 - sum(prefix)):
                prefix.append(exponent)
                generate_exponents(prefix, remaining_dimension - 1)
                prefix.pop()

        generate_exponents([], dimension)
        return {
            "type": function_type,
            "coefficients": coefficients,
            "dimension": dimension,
            "order": order,
            "exponents": exponent_vectors,
            "coefficient_order": "ascending_powers_from_last_independent_component",
            "evaluator_status": "supported",
        }
    if function_type == "StepFunction":
        fields = {
            "transition_start_time": 0.99,
            "transition_end_time": 1.01,
            "start_value": 0.0,
            "end_value": 1.0,
        }
        for field, default in tuple(fields.items()):
            raw = optional_text(function_node, field)
            if raw is not None:
                try:
                    fields[field] = float(raw)
                except ValueError as exc:
                    raise ValueError(f"StepFunction {field} 不是数值") from exc
        if not all(math.isfinite(value) for value in fields.values()):
            raise ValueError("StepFunction 参数必须全部是有限数值")
        if fields["transition_start_time"] == fields["transition_end_time"]:
            raise ValueError("StepFunction transition_start_time 与 transition_end_time 不能相等")
        return {
            "type": function_type,
            **fields,
            "interpolation": "simtk_quintic_smooth_step",
            "evaluator_status": "supported",
        }
    if function_type == "PiecewiseConstantFunction":
        raw_x = optional_text(function_node, "x")
        raw_y = optional_text(function_node, "y")
        if raw_x is None or raw_y is None:
            raise ValueError("PiecewiseConstantFunction 缺少 x 或 y 节点")
        try:
            x_values = [float(token) for token in raw_x.split()]
            y_values = [float(token) for token in raw_y.split()]
        except ValueError as exc:
            raise ValueError("PiecewiseConstantFunction x/y 包含非数值") from exc
        if len(x_values) < 2:
            raise ValueError("PiecewiseConstantFunction 至少需要两个数据节点")
        if len(x_values) != len(y_values):
            raise ValueError("PiecewiseConstantFunction x/y 节点数量必须相等")
        if not all(math.isfinite(value) for value in x_values + y_values):
            raise ValueError("PiecewiseConstantFunction x/y 必须全部是有限数值")
        if any(right <= left for left, right in zip(x_values, x_values[1:])):
            raise ValueError("PiecewiseConstantFunction x 节点必须严格递增")
        return {
            "type": function_type,
            "x": x_values,
            "y": y_values,
            "interpolation": "opensim_piecewise_constant",
            "boundary_behavior": "clamp_endpoint_values",
            "evaluator_status": "supported",
        }
    if function_type == "PiecewiseLinearFunction":
        raw_x = optional_text(function_node, "x")
        raw_y = optional_text(function_node, "y")
        if raw_x is None or raw_y is None:
            raise ValueError("PiecewiseLinearFunction 缺少 x 或 y 节点")
        try:
            x_values = [float(token) for token in raw_x.split()]
            y_values = [float(token) for token in raw_y.split()]
        except ValueError as exc:
            raise ValueError("PiecewiseLinearFunction x/y 包含非数值") from exc
        if len(x_values) < 2:
            raise ValueError("PiecewiseLinearFunction 至少需要两个数据节点")
        if len(x_values) != len(y_values):
            raise ValueError("PiecewiseLinearFunction x/y 节点数量必须相等")
        if not all(math.isfinite(value) for value in x_values + y_values):
            raise ValueError("PiecewiseLinearFunction x/y 必须全部是有限数值")
        if any(right < left for left, right in zip(x_values, x_values[1:])):
            raise ValueError("PiecewiseLinearFunction x 节点必须单调不减")
        slopes = [
            (y_values[index + 1] - y_values[index])
            / max(1e-7, x_values[index + 1] - x_values[index])
            for index in range(len(x_values) - 1)
        ]
        slopes.append(slopes[-1])
        return {
            "type": function_type,
            "x": x_values,
            "y": y_values,
            "slopes": slopes,
            "interpolation": "opensim_piecewise_linear",
            "extrapolation": "linear_endpoint_slope",
            "evaluator_status": "supported",
        }
    if function_type == "SimmSpline":
        raw_x = optional_text(function_node, "x")
        raw_y = optional_text(function_node, "y")
        if raw_x is None or raw_y is None:
            raise ValueError("SimmSpline 缺少 x 或 y 节点")
        try:
            x_values = [float(token) for token in raw_x.split()]
            y_values = [float(token) for token in raw_y.split()]
        except ValueError as exc:
            raise ValueError("SimmSpline x/y 包含非数值") from exc
        if len(x_values) < 2:
            raise ValueError("SimmSpline 至少需要两个数据节点")
        if len(x_values) != len(y_values):
            raise ValueError("SimmSpline x/y 节点数量必须相等")
        if not all(math.isfinite(value) for value in x_values + y_values):
            raise ValueError("SimmSpline x/y 必须全部是有限数值")
        if any(right <= left for left, right in zip(x_values, x_values[1:])):
            raise ValueError("SimmSpline x 节点必须严格递增")
        coefficients = _calculate_simm_spline_coefficients(x_values, y_values)
        return {
            "type": function_type,
            "x": x_values,
            "y": y_values,
            "spline_coefficients": coefficients,
            "interpolation": "opensim_simm_cubic",
            "extrapolation": "linear_endpoint_slope",
            "evaluator_status": "supported",
        }
    if function_type == "MultiplierFunction":
        raw_scale = optional_text(function_node, "scale")
        try:
            scale = 1.0 if raw_scale is None else float(raw_scale)
        except ValueError as exc:
            raise ValueError("MultiplierFunction scale 不是数值") from exc
        if not math.isfinite(scale):
            raise ValueError("MultiplierFunction scale 必须是有限数值")
        function_container = direct_child(function_node, "function")
        nested_nodes = list(function_container) if function_container is not None else []
        if len(nested_nodes) != 1:
            raise ValueError("MultiplierFunction 必须且只能包含一个嵌套 function")
        nested_definition = parse_function_definition(nested_nodes[0])
        if nested_definition is None or nested_definition.get("evaluator_status") != "supported":
            nested_type = nested_definition.get("type") if nested_definition else "missing"
            return {
                "type": function_type,
                "scale": scale,
                "function_definition": nested_definition,
                "evaluator_status": "unsupported_nested_function",
                "unsupported_nested_type": nested_type,
            }
        return {
            "type": function_type,
            "scale": scale,
            "function_definition": nested_definition,
            "evaluator_status": "supported",
        }
    return {"type": function_type, "evaluator_status": "unsupported_requires_opensim_runtime"}


def resolve_transform_axis_function(
    function_node: ET.Element | None, coordinates_raw: str | None
) -> tuple[dict[str, Any] | None, str]:
    """Mirror OpenSim SpatialTransform::connectToJoint default function rules."""
    if function_node is not None:
        return parse_function_definition(function_node), "explicit"
    references = [token for token in (coordinates_raw or "").replace(",", " ").split() if token]
    if len(references) == 1:
        return {
            "type": "LinearFunction",
            "coefficients": [1.0, 0.0],
            "coefficient_order": ["slope", "intercept"],
            "evaluator_status": "supported",
        }, "opensim_implicit_linear_default"
    if len(references) == 0:
        return {"type": "Constant", "value": 0.0, "evaluator_status": "supported"}, "opensim_implicit_constant_default"
    return None, "missing_function_with_multiple_coordinates"


# Reimplemented from the OpenSim SimmSpline algorithm; adapted for Python and strict input validation.
# Upstream: opensim-org/opensim-core OpenSim/Common/SimmSpline.cpp, commit 7e60ab548bd77562a78d1fdac1447a7bec64c17f (Apache-2.0).
def _calculate_simm_spline_coefficients(
    x_values: list[float], y_values: list[float]
) -> dict[str, list[float]]:
    """按 OpenSim SimmSpline.cpp 的三对角系数求解流程生成分段三次系数。"""
    n = len(x_values)
    b = [0.0] * n
    c = [0.0] * n
    d = [0.0] * n
    intervals = [max(1e-7, x_values[index + 1] - x_values[index]) for index in range(n - 1)]
    if n == 2:
        slope = (y_values[1] - y_values[0]) / intervals[0]
        b[0] = b[1] = slope
        return {"b": b, "c": c, "d": d}

    d[0] = intervals[0]
    c[1] = (y_values[1] - y_values[0]) / d[0]
    for i in range(1, n - 1):
        d[i] = intervals[i]
        b[i] = 2.0 * (d[i - 1] + d[i])
        c[i + 1] = (y_values[i + 1] - y_values[i]) / d[i]
        c[i] = c[i + 1] - c[i]

    b[0] = -d[0]
    b[n - 1] = -d[n - 2]
    c[0] = 0.0
    c[n - 1] = 0.0
    if n > 3:
        d31 = max(1e-7, x_values[3] - x_values[1])
        d20 = max(1e-7, x_values[2] - x_values[0])
        d1 = max(1e-7, x_values[n - 1] - x_values[n - 3])
        d2 = max(1e-7, x_values[n - 2] - x_values[n - 4])
        d30 = max(1e-7, x_values[3] - x_values[0])
        d3 = max(1e-7, x_values[n - 1] - x_values[n - 4])
        c[0] = (c[2] / d31 - c[1] / d20) * d[0] * d[0] / d30
        c[n - 1] = -(c[n - 2] / d1 - c[n - 3] / d2) * d[n - 2] * d[n - 2] / d3

    for i in range(1, n):
        factor = d[i - 1] / b[i - 1]
        b[i] -= factor * d[i - 1]
        c[i] -= factor * c[i - 1]

    c[n - 1] /= b[n - 1]
    for j in range(n - 1):
        i = n - 2 - j
        c[i] = (c[i] - d[i] * c[i + 1]) / b[i]

    b[n - 1] = (
        (y_values[n - 1] - y_values[n - 2]) / d[n - 2]
        + d[n - 2] * (c[n - 2] + 2.0 * c[n - 1])
    )
    for i in range(n - 1):
        b[i] = (
            (y_values[i + 1] - y_values[i]) / d[i]
            - d[i] * (c[i + 1] + 2.0 * c[i])
        )
        d[i] = (c[i + 1] - c[i]) / d[i]
        c[i] *= 3.0
    c[n - 1] *= 3.0
    d[n - 1] = d[n - 2]
    return {"b": b, "c": c, "d": d}


# Reimplemented from OpenSim PiecewiseLinearFunction.cpp; adapted for Python validation.
# Upstream author Peter Loan, Stanford University (2005-2017), Apache-2.0.
# Reimplemented from OpenSim PiecewiseConstantFunction.cpp; adapted for Python validation.
# Upstream author Peter Loan, Stanford University (2005-2017), Apache-2.0.
# Reimplemented from OpenSim StepFunction.cpp and SimTK Function::Step quintic interpolation.
# OpenSim author Ajay Seth; Simbody authors Peter Eastman and Michael Sherman; Apache-2.0.
def _function_coordinate_dimension(definition: dict[str, Any]) -> int:
    function_type = definition.get("type")
    if function_type == "MultivariatePolynomialFunction":
        return int(definition["dimension"])
    if function_type == "MultiplierFunction":
        nested = definition.get("function_definition")
        return _function_coordinate_dimension(nested) if isinstance(nested, dict) else 0
    return 1 if _scalar_function_requires_coordinate(definition) else 0


# Reimplemented from OpenSim MultivariatePolynomialFunction.h/.cpp; coefficient ordering follows upstream exponent enumeration.
# Upstream author Antoine Falisse; Copyright (c) 2017-19 Stanford University and the Authors; Apache-2.0.
def _evaluate_multivariate_polynomial(
    definition: dict[str, Any], coordinate_values: list[float]
) -> tuple[float, list[float], list[list[float]]]:
    """按 OpenSim 系数顺序求多元多项式值、梯度与数学 Hessian。"""
    if len(coordinate_values) != definition["dimension"]:
        raise ValueError("MultivariatePolynomialFunction 输入维度与定义不一致")
    value = 0.0
    gradient = [0.0] * len(coordinate_values)
    hessian = [[0.0 for _ in coordinate_values] for _ in coordinate_values]
    for coefficient, exponents in zip(definition["coefficients"], definition["exponents"]):
        term = float(coefficient)
        for coordinate, exponent in zip(coordinate_values, exponents):
            term *= coordinate ** exponent
        value += term
        for i, exponent_i in enumerate(exponents):
            if exponent_i == 0:
                continue
            derivative_term = float(coefficient) * exponent_i
            for k, (coordinate, exponent) in enumerate(zip(coordinate_values, exponents)):
                derivative_term *= coordinate ** (exponent - 1 if k == i else exponent)
            gradient[i] += derivative_term
            for j, exponent_j in enumerate(exponents):
                if i == j:
                    if exponent_i < 2:
                        continue
                    second_term = float(coefficient) * exponent_i * (exponent_i - 1)
                    for k, (coordinate, exponent) in enumerate(zip(coordinate_values, exponents)):
                        second_term *= coordinate ** (exponent - 2 if k == i else exponent)
                else:
                    if exponent_j == 0:
                        continue
                    second_term = float(coefficient) * exponent_i * exponent_j
                    for k, (coordinate, exponent) in enumerate(zip(coordinate_values, exponents)):
                        reduction = (1 if k == i or k == j else 0)
                        second_term *= coordinate ** (exponent - reduction)
                hessian[i][j] += second_term
    if not all(math.isfinite(value) for value in [value, *gradient, *(v for row in hessian for v in row)]):
        raise ValueError("MultivariatePolynomialFunction 求值或导数出现非有限数值")
    return value, gradient, hessian


def _evaluate_coordinate_function(
    definition: dict[str, Any], coordinate_values: list[float]
) -> tuple[float, list[float], list[list[float]]]:
    function_type = definition.get("type")
    if function_type == "MultivariatePolynomialFunction":
        return _evaluate_multivariate_polynomial(definition, coordinate_values)
    if function_type == "MultiplierFunction":
        nested = definition.get("function_definition")
        if not isinstance(nested, dict):
            raise ValueError("MultiplierFunction 缺少有效嵌套函数")
        value, gradient, hessian = _evaluate_coordinate_function(nested, coordinate_values)
        scale = float(definition["scale"])
        return (
            scale * value,
            [scale * item for item in gradient],
            [[scale * item for item in row] for row in hessian],
        )
    if len(coordinate_values) > 1:
        raise ValueError(f"{function_type} 仅支持单 Coordinate 输入")
    scalar_input = coordinate_values[0] if coordinate_values else 0.0
    value, derivative, second_derivative = _evaluate_scalar_function(definition, scalar_input)
    if coordinate_values:
        return value, [derivative], [[second_derivative]]
    return value, [], []


def _evaluate_step_function(
    definition: dict[str, Any], coordinate_value: float
) -> tuple[float, float, float]:
    """按 SimTK Function::Step 的五次平滑阶跃及一、二阶导数求值。"""
    x0 = definition["transition_start_time"]
    x1 = definition["transition_end_time"]
    y0 = definition["start_value"]
    y1 = definition["end_value"]
    interval = x1 - x0
    sign = 1.0 if interval > 0.0 else -1.0
    if (coordinate_value - x0) * sign <= 0.0:
        return y0, 0.0, 0.0
    if (coordinate_value - x1) * sign >= 0.0:
        return y1, 0.0, 0.0
    u = (coordinate_value - x0) / interval
    u2 = u * u
    u3 = u2 * u
    u4 = u3 * u
    u5 = u4 * u
    smooth = 6.0 * u5 - 15.0 * u4 + 10.0 * u3
    first_u = 30.0 * u2 * (1.0 - u) * (1.0 - u)
    second_u = 60.0 * u * (1.0 - u) * (1.0 - 2.0 * u)
    value_range = y1 - y0
    return (
        y0 + value_range * smooth,
        value_range * first_u / interval,
        value_range * second_u / (interval * interval),
    )


def _evaluate_piecewise_constant(
    definition: dict[str, Any], coordinate_value: float
) -> tuple[float, float, float]:
    """按 OpenSim PiecewiseConstantFunction 的阶梯值与端点钳制规则求值。"""
    xs, ys = definition["x"], definition["y"]
    x = coordinate_value
    if x <= xs[0]:
        return ys[0], 0.0, 0.0
    if x >= xs[-1]:
        return ys[-1], 0.0, 0.0
    index = bisect.bisect_right(xs, x) - 1
    return ys[index], 0.0, 0.0


def _evaluate_piecewise_linear(
    definition: dict[str, Any], coordinate_value: float
) -> tuple[float, float, float]:
    """按 OpenSim PiecewiseLinearFunction 的分段斜率与线性外推规则求值。"""
    xs, ys, slopes = definition["x"], definition["y"], definition["slopes"]
    x = coordinate_value
    if x < xs[0]:
        return ys[0] + (x - xs[0]) * slopes[0], slopes[0], 0.0
    if x > xs[-1]:
        return ys[-1] + (x - xs[-1]) * slopes[-1], slopes[-1], 0.0
    if x == xs[0]:
        return ys[0], slopes[0], 0.0
    if x == xs[-1]:
        return ys[-1], slopes[-1], 0.0
    index = bisect.bisect_right(xs, x) - 1
    index = min(max(index, 0), len(slopes) - 1)
    value = ys[index] + (x - xs[index]) * slopes[index]
    return value, slopes[index], 0.0


def _evaluate_simm_spline(
    definition: dict[str, Any], coordinate_value: float
) -> tuple[float, float, float]:
    """求值 OpenSim SIMM 分段三次样条及一、二阶导数；范围外线性外推。"""
    xs = definition["x"]
    ys = definition["y"]
    coefficients = definition["spline_coefficients"]
    b, c, d = coefficients["b"], coefficients["c"], coefficients["d"]
    n = len(xs)
    x = coordinate_value
    if x < xs[0]:
        return ys[0] + (x - xs[0]) * b[0], b[0], 0.0
    if x > xs[-1]:
        return ys[-1] + (x - xs[-1]) * b[-1], b[-1], 0.0
    if x == xs[0]:
        return ys[0], b[0], 2.0 * c[0]
    if x == xs[-1]:
        return ys[-1], b[-1], 2.0 * c[-1]

    low, high = 0, n
    while True:
        index = (low + high) // 2
        if x < xs[index]:
            high = index
        elif x > xs[index + 1]:
            low = index
        else:
            break
    dx = x - xs[index]
    value = ys[index] + dx * (b[index] + dx * (c[index] + dx * d[index]))
    derivative = b[index] + dx * (2.0 * c[index] + 3.0 * dx * d[index])
    second_derivative = 2.0 * c[index] + 6.0 * dx * d[index]
    return value, derivative, second_derivative


def _evaluate_scalar_function(
    definition: dict[str, Any], coordinate_value: float
) -> tuple[float, float, float]:
    """Evaluate supported scalar functions and their first two derivatives."""
    function_type = definition.get("type")
    if function_type == "Constant":
        return float(definition["value"]), 0.0, 0.0
    if function_type == "LinearFunction":
        slope, intercept = definition["coefficients"]
        return slope * coordinate_value + intercept, slope, 0.0
    if function_type == "StepFunction":
        return _evaluate_step_function(definition, coordinate_value)
    if function_type == "PiecewiseConstantFunction":
        return _evaluate_piecewise_constant(definition, coordinate_value)
    if function_type == "PiecewiseLinearFunction":
        return _evaluate_piecewise_linear(definition, coordinate_value)
    if function_type == "SimmSpline":
        return _evaluate_simm_spline(definition, coordinate_value)
    if function_type == "PolynomialFunction":
        coefficients = definition["coefficients"]
        value = 0.0
        for coefficient in coefficients:
            value = value * coordinate_value + coefficient
        derivative = 0.0
        for index, coefficient in enumerate(coefficients[:-1]):
            derivative = derivative * coordinate_value + coefficient * (len(coefficients) - 1 - index)
        second_derivative = 0.0
        degree = len(coefficients) - 1
        for index, coefficient in enumerate(coefficients[:-2]):
            power = degree - index
            second_derivative = second_derivative * coordinate_value + coefficient * power * (power - 1)
        return value, derivative, second_derivative
    if function_type == "MultiplierFunction":
        nested_value, nested_derivative, nested_second_derivative = _evaluate_scalar_function(
            definition["function_definition"], coordinate_value
        )
        scale = float(definition["scale"])
        return scale * nested_value, scale * nested_derivative, scale * nested_second_derivative
    raise ValueError(f"尚不支持的标量函数：{function_type}")


def _scalar_function_requires_coordinate(definition: dict[str, Any]) -> bool:
    function_type = definition.get("type")
    if function_type in ("LinearFunction", "PolynomialFunction", "MultivariatePolynomialFunction", "SimmSpline", "PiecewiseLinearFunction", "PiecewiseConstantFunction", "StepFunction"):
        return True
    if function_type == "MultiplierFunction":
        nested = definition.get("function_definition")
        return isinstance(nested, dict) and _scalar_function_requires_coordinate(nested)
    return False


def evaluate_transform_axis(axis: dict[str, Any], coordinate_values: dict[str, float]) -> dict[str, Any]:
    """Evaluate one supported TransformAxis scalar function; does not compose a Joint transform."""
    definition = axis.get("function_definition")
    if not isinstance(definition, dict) or definition.get("evaluator_status") != "supported":
        raise ValueError("该 TransformAxis 函数尚不支持独立求值，必须交由 OpenSim 运行时")
    raw_refs = axis.get("coordinates_raw") or ""
    references = [token for token in raw_refs.replace(",", " ").split() if token]
    coordinate_dimension = _function_coordinate_dimension(definition)
    if len(references) != coordinate_dimension:
        raise ValueError(
            f"{definition['type']} TransformAxis 引用 {len(references)} 个 Coordinate，"
            f"但函数维度要求 {coordinate_dimension} 个"
        )
    values: list[float] = []
    for coordinate_name in references:
        if coordinate_name not in coordinate_values:
            raise ValueError(f"缺少 Coordinate 值：{coordinate_name}")
        coordinate_value = float(coordinate_values[coordinate_name])
        if not math.isfinite(coordinate_value):
            raise ValueError(f"Coordinate {coordinate_name} 不是有限数值")
        values.append(coordinate_value)
    value, gradient, hessian = _evaluate_coordinate_function(definition, values)
    if not math.isfinite(value):
        raise ValueError("TransformAxis 函数求值结果不是有限数值")
    if not all(math.isfinite(item) for item in gradient):
        raise ValueError("TransformAxis 一阶导数结果不是有限数值")
    if not all(math.isfinite(item) for row in hessian for item in row):
        raise ValueError("TransformAxis 二阶导数结果不是有限数值")
    derivatives = dict(zip(references, gradient))
    second_derivatives = {
        name: dict(zip(references, hessian[index]))
        for index, name in enumerate(references)
    }
    derivative = gradient[0] if len(gradient) == 1 else (0.0 if not gradient else None)
    second_derivative = (
        hessian[0][0] if len(hessian) == 1 else (0.0 if not hessian else None)
    )
    raw_axis = axis.get("axis_raw") or ""
    try:
        vector = [float(token) for token in raw_axis.split()]
    except ValueError as exc:
        raise ValueError("TransformAxis axis 包含非数值") from exc
    if len(vector) != 3 or not all(math.isfinite(component) for component in vector):
        raise ValueError("TransformAxis axis 必须包含三个有限数值")
    norm = math.sqrt(sum(component * component for component in vector))
    if abs(norm - 1.0) > 1e-6:
        raise ValueError("TransformAxis axis 必须是单位向量；拒绝自动归一化")
    return {
        "axis_name": axis.get("name"),
        "coordinate_name": references[0] if len(references) == 1 else None,
        "coordinate_names": references,
        "derivatives_wrt_coordinates": derivatives,
        "second_derivatives_wrt_coordinates": second_derivatives,
        "scalar_value": value,
        "derivative_wrt_coordinate": derivative,
        "second_derivative_wrt_coordinate": second_derivative,
        "axis_vector": vector,
        "vector_component": [component * value for component in vector],
        "output_unit": axis.get("output_unit"),
        "execution": "evaluated_single_axis_only",
        "joint_transform_composition": "not_implemented",
    }


def evaluate_spatial_transform_axes(
    axes: list[dict[str, Any]], coordinate_values: dict[str, float]
) -> dict[str, Any]:
    """Evaluate six scalar axis functions in OpenSim order; deliberately does not compose a 4x4 transform."""
    layout = validate_spatial_transform_layout(axes)
    if layout["status"] == "errors":
        raise ValueError("SpatialTransform 结构审计失败，拒绝求值")
    by_name = {axis.get("name"): axis for axis in axes}
    values: list[dict[str, Any]] = []
    defaulted = {item["name"]: item for item in layout["defaulted_axes"]}
    for name in layout["expected_axis_order"]:
        axis = by_name.get(name)
        if axis is None:
            fallback = defaulted[name]
            values.append({
                "axis_name": name,
                "axis_vector": fallback["axis"],
                "scalar_value": 0.0,
                "vector_component": [0.0, 0.0, 0.0],
                "function_origin": fallback["origin"],
                "execution": "evaluated_default_axis_scalar",
            })
            continue
        evaluated = evaluate_transform_axis(axis, coordinate_values)
        evaluated["function_origin"] = axis.get("function_origin", "explicit")
        values.append(evaluated)
    return {
        "axes": values,
        "axis_order": layout["expected_axis_order"],
        "rotation_components": values[:3],
        "translation_components": values[3:],
        "execution": "evaluated_six_axis_scalars_only",
        "matrix_composition": "not_implemented",
        "reverse_semantics": "not_applied",
    }


def _multiply_rotation_matrices(left: list[list[float]], right: list[list[float]]) -> list[list[float]]:
    return [
        [sum(left[row][k] * right[k][column] for k in range(3)) for column in range(3)]
        for row in range(3)
    ]


def _axis_angle_rotation(axis: list[float], angle: float) -> list[list[float]]:
    """Rodrigues active rotation matrix for a unit axis and radian angle."""
    x, y, z = axis
    c = math.cos(angle)
    sine = math.sin(angle)
    one_minus_c = 1.0 - c
    return [
        [c + x*x*one_minus_c, x*y*one_minus_c - z*sine, x*z*one_minus_c + y*sine],
        [y*x*one_minus_c + z*sine, c + y*y*one_minus_c, y*z*one_minus_c - x*sine],
        [z*x*one_minus_c - y*sine, z*y*one_minus_c + x*sine, c + z*z*one_minus_c],
    ]


def compose_opensim_spatial_transform(
    evaluated: dict[str, Any]
) -> dict[str, Any]:
    """Compose OpenSim FunctionBased X_FM: R1*R2*R3 and fixed-axis translation sum."""
    axes = evaluated.get("axes")
    expected = ["rotation1", "rotation2", "rotation3",
                "translation1", "translation2", "translation3"]
    if not isinstance(axes, list) or len(axes) != 6:
        raise ValueError("SpatialTransform 必须包含六个已求值轴")
    if [axis.get("axis_name") for axis in axes] != expected:
        raise ValueError("SpatialTransform 六轴顺序不正确")
    rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    translation = [0.0, 0.0, 0.0]
    for index in range(3):
        axis = axes[index]
        vector = axis.get("axis_vector")
        angle = axis.get("scalar_value")
        if (not isinstance(vector, list) or len(vector) != 3
                or not all(math.isfinite(float(value)) for value in vector)
                or not math.isfinite(float(angle))):
            raise ValueError(f"{expected[index]} 轴向或角度非法")
        norm = math.sqrt(sum(float(value) ** 2 for value in vector))
        if abs(norm - 1.0) > 1e-6:
            raise ValueError(f"{expected[index]} 轴向必须为单位向量")
        rotation = _multiply_rotation_matrices(
            rotation, _axis_angle_rotation([float(value) for value in vector], float(angle))
        )
    for index in range(3, 6):
        axis = axes[index]
        vector = axis.get("axis_vector")
        distance = axis.get("scalar_value")
        if (not isinstance(vector, list) or len(vector) != 3
                or not all(math.isfinite(float(value)) for value in vector)
                or not math.isfinite(float(distance))):
            raise ValueError(f"{expected[index]} 轴向或位移非法")
        norm = math.sqrt(sum(float(value) ** 2 for value in vector))
        if abs(norm - 1.0) > 1e-6:
            raise ValueError(f"{expected[index]} 轴向必须为单位向量")
        for component in range(3):
            translation[component] += float(vector[component]) * float(distance)
    matrix = [
        [*rotation[0], translation[0]],
        [*rotation[1], translation[1]],
        [*rotation[2], translation[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]
    if not all(math.isfinite(value) for row in matrix for value in row):
        raise ValueError("SpatialTransform 组合结果包含非有限数值")
    return {
        "rotation_matrix_3x3": rotation,
        "translation_vector": translation,
        "homogeneous_matrix_4x4": matrix,
        "transform_convention": "X_FM",
        "rotation_composition": "R1 * R2 * R3",
        "translation_composition": "sum(axis_i * scalar_i) in fixed F axes",
        "source_semantics": "Simbody MobilizedBody::FunctionBased",
        "execution": "composed_spatial_transform_only",
        "frame_offsets_applied": False,
        "reverse_applied": False,
    }


def _multiply_homogeneous_transforms(
    left: list[list[float]], right: list[list[float]]
) -> list[list[float]]:
    return [
        [sum(left[row][k] * right[k][column] for k in range(4)) for column in range(4)]
        for row in range(4)
    ]


def _validate_rigid_homogeneous_transform(matrix: Any, field: str) -> list[list[float]]:
    if (not isinstance(matrix, list) or len(matrix) != 4
            or any(not isinstance(row, list) or len(row) != 4 for row in matrix)):
        raise ValueError(f"{field} 必须是 4×4 矩阵")
    result = [[float(value) for value in row] for row in matrix]
    if not all(math.isfinite(value) for row in result for value in row):
        raise ValueError(f"{field} 包含非有限数值")
    if any(abs(result[3][index] - expected) > 1e-9
           for index, expected in enumerate([0.0, 0.0, 0.0, 1.0])):
        raise ValueError(f"{field} 的齐次矩阵末行非法")
    rotation = [row[:3] for row in result[:3]]
    for i in range(3):
        for j in range(3):
            dot_value = sum(rotation[k][i] * rotation[k][j] for k in range(3))
            expected = 1.0 if i == j else 0.0
            if abs(dot_value - expected) > 1e-6:
                raise ValueError(f"{field} 的旋转部分不是正交矩阵")
    determinant = (
        rotation[0][0] * (rotation[1][1]*rotation[2][2] - rotation[1][2]*rotation[2][1])
        - rotation[0][1] * (rotation[1][0]*rotation[2][2] - rotation[1][2]*rotation[2][0])
        + rotation[0][2] * (rotation[1][0]*rotation[2][1] - rotation[1][1]*rotation[2][0])
    )
    if abs(determinant - 1.0) > 1e-6:
        raise ValueError(f"{field} 的旋转部分行列式必须为 +1")
    return result


def _invert_rigid_homogeneous_transform(matrix: list[list[float]]) -> list[list[float]]:
    rotation = [row[:3] for row in matrix[:3]]
    translation = [matrix[row][3] for row in range(3)]
    inverse_rotation = [[rotation[column][row] for column in range(3)] for row in range(3)]
    inverse_translation = [
        -sum(inverse_rotation[row][column] * translation[column] for column in range(3))
        for row in range(3)
    ]
    return [
        [*inverse_rotation[0], inverse_translation[0]],
        [*inverse_rotation[1], inverse_translation[1]],
        [*inverse_rotation[2], inverse_translation[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]


# Reimplemented from OpenSim CustomJoint/SpatialTransform and Simbody MobilizedBody::FunctionBased semantics.
# Upstream authors: Frank C. Anderson, Peter Loan, Ajay Seth; Simbody: Peter Eastman (contributor Ajay Seth); Apache-2.0.
def compute_opensim_custom_joint_velocity_jacobian(
    evaluated: dict[str, Any],
    coordinates: list[dict[str, Any]],
) -> dict[str, Any]:
    """计算 CustomJoint SpatialTransform 的 qdot→父 Frame 空间速度雅可比。"""
    axes = evaluated.get("axes")
    expected = ["rotation1", "rotation2", "rotation3",
                "translation1", "translation2", "translation3"]
    if not isinstance(axes, list) or len(axes) != 6:
        raise ValueError("CustomJoint 雅可比必须包含六个已求值 TransformAxis")
    if [axis.get("axis_name") for axis in axes] != expected:
        raise ValueError("CustomJoint 雅可比六轴顺序不正确")
    column_order = [item.get("name") for item in coordinates]
    if any(not isinstance(name, str) or not name for name in column_order):
        raise ValueError("CustomJoint Coordinate 缺少有效名称")
    if len(set(column_order)) != len(column_order):
        raise ValueError("CustomJoint Coordinate 名称重复")
    column_index = {name: index for index, name in enumerate(column_order)}
    jacobian = [[0.0 for _ in column_order] for _ in range(6)]
    rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]

    def add_column(name: str | None, angular: list[float], linear: list[float]) -> None:
        if name is None:
            return
        if name not in column_index:
            raise ValueError(f"TransformAxis 引用了不属于该 CustomJoint 的 Coordinate：{name}")
        column = column_index[name]
        for row in range(3):
            jacobian[row][column] += angular[row]
            jacobian[row + 3][column] += linear[row]

    for index in range(3):
        axis = axes[index]
        vector = axis.get("axis_vector")
        angle = axis.get("scalar_value")
        derivatives = axis.get("derivatives_wrt_coordinates") or {}
        if not derivatives and axis.get("coordinate_name") is not None:
            derivatives = {axis["coordinate_name"]: axis.get("derivative_wrt_coordinate", 0.0)}
        if (not isinstance(vector, list) or len(vector) != 3
                or not all(math.isfinite(float(value)) for value in vector)
                or not math.isfinite(float(angle))
                or not isinstance(derivatives, dict)
                or not all(math.isfinite(float(value)) for value in derivatives.values())):
            raise ValueError(f"{expected[index]} 轴数据或导数非法")
        axis_vector = [float(value) for value in vector]
        norm = math.sqrt(sum(value * value for value in axis_vector))
        if abs(norm - 1.0) > 1e-6:
            raise ValueError(f"{expected[index]} 轴向必须为单位向量")
        axis_in_parent = [
            sum(rotation[row][k] * axis_vector[k] for k in range(3))
            for row in range(3)
        ]
        for name, derivative in derivatives.items():
            add_column(name, [float(derivative) * value for value in axis_in_parent],
                       [0.0, 0.0, 0.0])
        rotation = _multiply_rotation_matrices(
            rotation, _axis_angle_rotation(axis_vector, float(angle))
        )

    for index in range(3, 6):
        axis = axes[index]
        vector = axis.get("axis_vector")
        derivatives = axis.get("derivatives_wrt_coordinates") or {}
        if not derivatives and axis.get("coordinate_name") is not None:
            derivatives = {axis["coordinate_name"]: axis.get("derivative_wrt_coordinate", 0.0)}
        if (not isinstance(vector, list) or len(vector) != 3
                or not all(math.isfinite(float(value)) for value in vector)
                or not isinstance(derivatives, dict)
                or not all(math.isfinite(float(value)) for value in derivatives.values())):
            raise ValueError(f"{expected[index]} 轴数据或导数非法")
        axis_vector = [float(value) for value in vector]
        norm = math.sqrt(sum(value * value for value in axis_vector))
        if abs(norm - 1.0) > 1e-6:
            raise ValueError(f"{expected[index]} 轴向必须为单位向量")
        for name, derivative in derivatives.items():
            add_column(name, [0.0, 0.0, 0.0],
                       [float(derivative) * value for value in axis_vector])

    if not all(math.isfinite(value) for row in jacobian for value in row):
        raise ValueError("CustomJoint 空间速度雅可比包含非有限数值")
    return {
        "spatial_velocity_jacobian_6xn": jacobian,
        "row_order": ["angular_x", "angular_y", "angular_z",
                      "linear_x", "linear_y", "linear_z"],
        "column_order": column_order,
        "speed_convention": "coordinate_rates",
        "jacobian_semantics": "TransformAxis qdot to parent_frame spatial velocity",
        "coordinate_rate_mapping": "identity",
        "jacobian_time_derivative": "not_implemented",
        "execution": "custom_joint_spatial_transform_analytic_jacobian",
    }



def compute_opensim_custom_joint_acceleration_kinematics(
    axes: list[dict[str, Any]],
    coordinate_values: dict[str, float],
    coordinate_rates: dict[str, float],
    coordinate_accelerations: dict[str, float],
    coordinates: list[dict[str, Any]],
    finite_difference_step: float = 1e-5,
) -> dict[str, Any]:
    """Compute J, directional Jdot, and spatial acceleration bias for CustomJoint.

    Jdot is evaluated by a centered directional finite difference along qdot.
    This is an explicit numerical approximation, not an analytic derivative.
    """
    names = [item.get("name") for item in coordinates]
    if (any(not isinstance(name, str) or not name for name in names)
            or len(set(names)) != len(names)):
        raise ValueError("CustomJoint 加速度映射的 Coordinate 列表非法")
    if not math.isfinite(finite_difference_step) or finite_difference_step <= 0:
        raise ValueError("有限差分步长必须为正的有限数值")
    for label, values in (("Coordinate", coordinate_values),
                          ("Coordinate 速度", coordinate_rates),
                          ("Coordinate 加速度", coordinate_accelerations)):
        if not isinstance(values, dict):
            raise ValueError(f"{label} 输入必须为映射")
        if any(not math.isfinite(float(value)) for value in values.values()):
            raise ValueError(f"{label} 输入包含非有限数值")
    if set(coordinate_values) != set(names):
        raise ValueError("Coordinate 当前值必须与关节 Coordinate 列表完全一致")
    if set(coordinate_rates) != set(names):
        raise ValueError("Coordinate 速度必须与关节 Coordinate 列表完全一致")
    if set(coordinate_accelerations) != set(names):
        raise ValueError("Coordinate 加速度必须与关节 Coordinate 列表完全一致")

    def jacobian_at(values: dict[str, float]) -> list[list[float]]:
        evaluated = evaluate_spatial_transform_axes(axes, values)
        return compute_opensim_custom_joint_velocity_jacobian(
            evaluated, coordinates
        )["spatial_velocity_jacobian_6xn"]

    current = jacobian_at(coordinate_values)
    speed = [float(coordinate_rates[name]) for name in names]
    acceleration = [float(coordinate_accelerations[name]) for name in names]
    q_plus = {
        name: float(coordinate_values[name]) + finite_difference_step * speed[index]
        for index, name in enumerate(names)
    }
    q_minus = {
        name: float(coordinate_values[name]) - finite_difference_step * speed[index]
        for index, name in enumerate(names)
    }
    plus = jacobian_at(q_plus)
    minus = jacobian_at(q_minus)
    jacobian_dot = [
        [(plus[row][column] - minus[row][column]) / (2.0 * finite_difference_step)
         for column in range(len(names))]
        for row in range(6)
    ]
    bias = [
        sum(jacobian_dot[row][column] * speed[column] for column in range(len(names)))
        for row in range(6)
    ]
    mapped_acceleration = [
        sum(current[row][column] * acceleration[column] for column in range(len(names)))
        + bias[row]
        for row in range(6)
    ]
    if not all(math.isfinite(value)
               for matrix in (current, jacobian_dot)
               for row in matrix for value in row):
        raise ValueError("CustomJoint 加速度映射包含非有限数值")
    if not all(math.isfinite(value) for value in [*bias, *mapped_acceleration]):
        raise ValueError("CustomJoint 空间加速度结果包含非有限数值")
    return {
        "spatial_velocity_jacobian_6xn": current,
        "jacobian_time_derivative_6xn": jacobian_dot,
        "coordinate_rate_vector": speed,
        "coordinate_acceleration_vector": acceleration,
        "spatial_acceleration_bias_6": bias,
        "spatial_acceleration_6": mapped_acceleration,
        "row_order": ["angular_x", "angular_y", "angular_z",
                      "linear_x", "linear_y", "linear_z"],
        "column_order": names,
        "acceleration_mapping": "spatial_acceleration = J*qddot + Jdot*qdot",
        "jacobian_time_derivative_method": "centered_directional_finite_difference",
        "finite_difference_step": finite_difference_step,
        "precision_note": "numerical approximation; analytic Jdot not implemented",
        "execution": "custom_joint_numerical_acceleration_kinematics",
    }


def compose_opensim_joint_frame_transform(
    parent_body_to_joint_frame: list[list[float]],
    joint_transform: dict[str, Any],
    child_body_to_joint_frame: list[list[float]],
    reverse: bool = False,
) -> dict[str, Any]:
    """Compose X_PB = X_PF * X_FM * inverse(X_BM) for a forward joint."""
    if reverse:
        raise ValueError("reverse=true 的关节树方向尚未实现；拒绝按 forward 公式猜测")
    x_pf = _validate_rigid_homogeneous_transform(
        parent_body_to_joint_frame, "parent_body_to_joint_frame"
    )
    x_bm = _validate_rigid_homogeneous_transform(
        child_body_to_joint_frame, "child_body_to_joint_frame"
    )
    x_fm = _validate_rigid_homogeneous_transform(
        joint_transform.get("homogeneous_matrix_4x4"), "joint_transform"
    )
    x_pb = _multiply_homogeneous_transforms(
        _multiply_homogeneous_transforms(x_pf, x_fm),
        _invert_rigid_homogeneous_transform(x_bm),
    )
    return {
        "body_transform_parent_to_child": x_pb,
        "composition": "X_PB = X_PF * X_FM * inverse(X_BM)",
        "reverse": False,
        "execution": "forward_joint_frame_composition",
        "world_fk": "not_computed",
    }


def resolve_opensim_frame_socket(
    socket: str, bodies: set[str], joints: list[dict[str, Any]],
    body_frames: dict[str, list[dict[str, Any]]] | None = None,
    visited: set[str] | None = None,
) -> dict[str, Any]:
    """Resolve Body and Joint-owned Frame sockets without anatomical inference."""
    visited = set() if visited is None else visited
    value = socket.strip()
    if value in visited:
        return {"status": "unresolved", "reason": "frame_socket_cycle", "chain": [value]}
    visited.add(value)
    if value in ("/ground", "ground"):
        return {"status": "resolved", "body": "ground", "chain": [value]}
    parts = [part for part in value.split("/") if part]
    if len(parts) == 2 and parts[0] == "bodyset":
        if parts[1] not in bodies:
            return {"status": "unresolved", "reason": "body_not_found", "chain": [value]}
        return {"status": "resolved", "body": parts[1], "chain": [value]}
    if len(parts) == 3 and parts[0] == "bodyset":
        if parts[1] not in bodies:
            return {"status": "unresolved", "reason": "body_not_found", "chain": [value]}
        frame = next((item for item in (body_frames or {}).get(parts[1], [])
                      if item.get("name") == parts[2]), None)
        if frame is None:
            return {"status": "unresolved", "reason": "frame_not_found", "chain": [value]}
        parent_socket = frame.get("socket_parent")
        if not parent_socket:
            return {"status": "unresolved", "reason": "frame_parent_socket_missing", "chain": [value]}
        parent = resolve_opensim_frame_socket(parent_socket, bodies, joints, body_frames, visited)
        return {"status": parent["status"], "body": parent.get("body"),
                "reason": parent.get("reason"), "chain": [value, *parent.get("chain", [])]}
    if len(parts) == 3 and parts[0] == "jointset":
        joint = next((item for item in joints if item.get("name") == parts[1]), None)
        if joint is None:
            return {"status": "unresolved", "reason": "joint_not_found", "chain": [value]}
        frame = next((item for item in joint.get("frames", []) if item.get("name") == parts[2]), None)
        if frame is None:
            return {"status": "unresolved", "reason": "frame_not_found", "chain": [value]}
        parent_socket = frame.get("socket_parent")
        if not parent_socket:
            return {"status": "unresolved", "reason": "frame_parent_socket_missing", "chain": [value]}
        parent = resolve_opensim_frame_socket(parent_socket, bodies, joints, body_frames, visited)
        return {"status": parent["status"], "body": parent.get("body"),
                "reason": parent.get("reason"), "chain": [value, *parent.get("chain", [])]}
    return {"status": "unclassified", "reason": "unsupported_socket_path", "chain": [value]}


def audit_opensim_joint_body_graph(
    bodies: set[str], joints: list[dict[str, Any]],
    body_frames: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Build a directed Body graph from Joint sockets and detect ambiguous parents/cycles."""
    edges = []
    issues = []
    for joint in joints:
        parent = resolve_opensim_frame_socket(joint.get("parent_frame_socket") or "", bodies, joints, body_frames)
        child = resolve_opensim_frame_socket(joint.get("child_frame_socket") or "", bodies, joints, body_frames)
        if parent["status"] == "resolved" and child["status"] == "resolved":
            if child["body"] != "ground":
                edges.append({"joint": joint["name"], "parent": parent["body"], "child": child["body"]})
        else:
            issues.append({"severity": "warning", "code": "joint_body_edge_unresolved",
                           "joint": joint["name"],
                           "detail": f"父端解析={parent['status']}，子端解析={child['status']}"})
    parents_by_child: dict[str, set[str]] = {}
    adjacency: dict[str, set[str]] = {body: set() for body in bodies}
    for edge in edges:
        parents_by_child.setdefault(edge["child"], set()).add(edge["parent"])
        adjacency.setdefault(edge["parent"], set()).add(edge["child"])
    for child, parents in parents_by_child.items():
        if len(parents) > 1:
            issues.append({"severity": "error", "code": "body_multiple_joint_parents",
                           "joint": "*",
                           "detail": f"Body {child} 被多个父 Body 连接：{sorted(parents)}"})
    colors: dict[str, int] = {body: 0 for body in bodies}
    cycle_nodes: set[str] = set()
    def visit(node: str, stack: list[str]) -> None:
        colors[node] = 1
        stack.append(node)
        for child in adjacency.get(node, set()):
            if colors.get(child, 0) == 0:
                visit(child, stack)
            elif colors.get(child) == 1:
                cycle_nodes.update(stack[stack.index(child):])
        stack.pop()
        colors[node] = 2
    for body in bodies:
        if colors.get(body, 0) == 0:
            visit(body, [])
    cycles = sorted(cycle_nodes)
    if cycles:
        issues.append({"severity": "error", "code": "body_joint_graph_cycle",
                       "joint": "*", "detail": f"Body 关节图存在循环：{sorted(set(cycles))}"})
    return {"edges": edges,
            "root_bodies": sorted(body for body in bodies if body not in parents_by_child),
            "issues": issues,
            "status": "errors" if any(item["severity"] == "error" for item in issues)
                      else ("warnings" if issues else "passed")}


def compose_opensim_ellipsoid_joint_motion(
    coordinates: list[dict[str, Any]],
    coordinate_values: dict[str, float],
    radii_x_y_z: list[float],
    mirror_axis: str | None = None,
) -> dict[str, Any]:
    """Compose the OpenSim/Simbody Ellipsoid mobilizer transform X_FM."""
    if len(coordinates) != 3:
        raise ValueError(f"EllipsoidJoint 需要 3 个 Coordinate，模型实际提供 {len(coordinates)} 个")
    if (not isinstance(radii_x_y_z, list) or len(radii_x_y_z) != 3
            or not all(math.isfinite(float(value)) and float(value) > 0
                       for value in radii_x_y_z)):
        raise ValueError("EllipsoidJoint radii_x_y_z 必须包含三个正的有限半轴长度")
    if mirror_axis not in (None, "", "x", "y", "z"):
        raise ValueError("EllipsoidJoint mirror_axis 只能是 x、y、z 或省略")

    values: list[float] = []
    names: list[str] = []
    for coordinate in coordinates:
        name = coordinate.get("name")
        if not name or name not in coordinate_values:
            raise ValueError(f"EllipsoidJoint 缺少显式 Coordinate 状态：{name or '<unnamed>'}")
        if coordinate.get("motion_type_effective") != "rotational":
            raise ValueError(f"EllipsoidJoint Coordinate {name} 必须为 rotational")
        value = float(coordinate_values[name])
        if not math.isfinite(value):
            raise ValueError(f"EllipsoidJoint Coordinate {name} 必须是有限数值")
        names.append(name)
        values.append(value)

    rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    for axis, angle in zip(
        ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]),
        values,
    ):
        rotation = _multiply_rotation_matrices(
            rotation, _axis_angle_rotation(list(axis), angle)
        )

    # Simbody's Ellipsoid mobilizer places M on the ellipsoid using p=diag(a,b,c)*Mz.
    normal = [rotation[row][2] for row in range(3)]
    translation = [float(radii_x_y_z[i]) * normal[i] for i in range(3)]
    signs = [-1.0 if mirror_axis == axis else 1.0 for axis in ("x", "y", "z")]
    if mirror_axis:
        rotation = [
            [rotation[i][j] * signs[i] * signs[j] for j in range(3)]
            for i in range(3)
        ]
        translation = [signs[i] * translation[i] for i in range(3)]

    matrix = [
        [*rotation[0], translation[0]],
        [*rotation[1], translation[1]],
        [*rotation[2], translation[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]
    return {
        "homogeneous_matrix_4x4": matrix,
        "transform_convention": "X_FM",
        "execution": "native_opensim_ellipsoid_mobilizer",
        "coordinate_values": dict(zip(names, values)),
        "rotation_sequence": "body_fixed_XYZ",
        "translation_constraint": "ellipsoid_surface_p_equals_diag_radii_times_Mz",
        "radii_x_y_z": [float(value) for value in radii_x_y_z],
        "mirror_axis": mirror_axis or None,
    }


def compose_opensim_native_joint_motion(
    joint_type: str,
    coordinates: list[dict[str, Any]],
    coordinate_values: dict[str, float],
    joint_properties: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose explicitly supported native OpenSim mobilizer transforms."""
    expected_count = {
        "WeldJoint": 0, "PinJoint": 1, "SliderJoint": 1,
        "BallJoint": 3, "FreeJoint": 6, "EllipsoidJoint": 3,
        "UniversalJoint": 2, "GimbalJoint": 3, "PlanarJoint": 3,
    }
    if joint_type not in expected_count:
        raise ValueError(f"原生 Joint 类型 {joint_type} 尚未实现独立运动学求解")
    if len(coordinates) != expected_count[joint_type]:
        raise ValueError(
            f"{joint_type} 需要 {expected_count[joint_type]} 个 Coordinate，"
            f"模型实际提供 {len(coordinates)} 个"
        )
    if joint_type == "EllipsoidJoint":
        properties = joint_properties or {}
        return compose_opensim_ellipsoid_joint_motion(
            coordinates,
            coordinate_values,
            properties.get("radii_x_y_z"),
            properties.get("mirror_axis"),
        )
    if joint_type == "PlanarJoint":
        values: list[float] = []
        names: list[str] = []
        expected_motion = ["rotational", "translational", "translational"]
        for index, coordinate in enumerate(coordinates):
            name = coordinate.get("name")
            if not name or name not in coordinate_values:
                raise ValueError(f"PlanarJoint 缺少显式 Coordinate 状态：{name or '<unnamed>'}")
            if coordinate.get("motion_type_effective") != expected_motion[index]:
                raise ValueError(f"PlanarJoint Coordinate {name} 必须为 {expected_motion[index]}")
            value = float(coordinate_values[name])
            if not math.isfinite(value):
                raise ValueError(f"PlanarJoint Coordinate {name} 必须是有限数值")
            names.append(name)
            values.append(value)
        rotation = _axis_angle_rotation([0.0, 0.0, 1.0], values[0])
        matrix = [
            [*rotation[0], values[1]],
            [*rotation[1], values[2]],
            [*rotation[2], 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
        return {
            "homogeneous_matrix_4x4": matrix,
            "transform_convention": "X_FM",
            "execution": "native_planar_joint_mobilizer",
            "coordinate_values": dict(zip(names, values)),
            "rotation_axis": "parent_frame_z",
            "translation_axes": "parent_frame_xy",
        }
    if joint_type == "WeldJoint":
        matrix = _identity_homogeneous_transform()
        return {
            "homogeneous_matrix_4x4": matrix,
            "transform_convention": "X_FM",
            "execution": "native_weld_joint_identity",
            "coordinate_values": {},
        }

    if joint_type in ("BallJoint", "FreeJoint", "UniversalJoint", "GimbalJoint"):
        rotation_count = 2 if joint_type == "UniversalJoint" else 3
        expected_motion = (
            ["rotational"] * rotation_count
            if joint_type != "FreeJoint"
            else ["rotational"] * 3 + ["translational"] * 3
        )
        values: list[float] = []
        names: list[str] = []
        for index, coordinate in enumerate(coordinates):
            name = coordinate.get("name")
            if not name or name not in coordinate_values:
                raise ValueError(
                    f"{joint_type} 缺少显式 Coordinate 状态：{name or '<unnamed>'}"
                )
            if coordinate.get("motion_type_effective") != expected_motion[index]:
                raise ValueError(
                    f"{joint_type} Coordinate {name} 必须为 {expected_motion[index]}"
                )
            value = float(coordinate_values[name])
            if not math.isfinite(value):
                raise ValueError(f"{joint_type} Coordinate {name} 必须是有限数值")
            names.append(name)
            values.append(value)

        rotation = [[1.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0],
                    [0.0, 0.0, 1.0]]
        axes = (
            ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0])
            if joint_type == "UniversalJoint"
            else ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0])
        )
        for axis, angle in zip(axes, values[:rotation_count]):
            rotation = _multiply_rotation_matrices(
                rotation, _axis_angle_rotation(list(axis), angle)
            )
        translation = (
            values[3:6] if joint_type == "FreeJoint" else [0.0, 0.0, 0.0]
        )
        matrix = [
            [*rotation[0], translation[0]],
            [*rotation[1], translation[1]],
            [*rotation[2], translation[2]],
            [0.0, 0.0, 0.0, 1.0],
        ]
        return {
            "homogeneous_matrix_4x4": matrix,
            "transform_convention": "X_FM",
            "execution": f"native_{joint_type.lower()}_mobilizer",
            "coordinate_values": dict(zip(names, values)),
            "rotation_sequence": (
                "body_fixed_XY" if joint_type == "UniversalJoint" else "body_fixed_XYZ"
            ),
            "translation_sequence": "parent_frame_XYZ" if joint_type == "FreeJoint" else None,
        }

    coordinate = coordinates[0]
    name = coordinate.get("name")
    if not name or name not in coordinate_values:
        raise ValueError(f"{joint_type} 缺少显式 Coordinate 状态：{name or '<unnamed>'}")
    value = float(coordinate_values[name])
    if not math.isfinite(value):
        raise ValueError(f"{joint_type} Coordinate 必须是有限数值")
    motion_type = coordinate.get("motion_type_effective")
    if joint_type == "PinJoint":
        if motion_type != "rotational":
            raise ValueError("PinJoint Coordinate 必须为 rotational")
        rotation = _axis_angle_rotation([0.0, 0.0, 1.0], value)
        translation = [0.0, 0.0, 0.0]
    else:
        if motion_type != "translational":
            raise ValueError("SliderJoint Coordinate 必须为 translational")
        rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        translation = [value, 0.0, 0.0]
    matrix = [
        [*rotation[0], translation[0]],
        [*rotation[1], translation[1]],
        [*rotation[2], translation[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]
    return {
        "homogeneous_matrix_4x4": matrix,
        "transform_convention": "X_FM",
        "execution": f"native_{joint_type.lower()}_mobilizer",
        "coordinate_values": {name: value},
        "axis": [0.0, 0.0, 1.0] if joint_type == "PinJoint" else [1.0, 0.0, 0.0],
    }


def compute_opensim_native_joint_velocity_jacobian(
    joint_type: str,
    coordinates: list[dict[str, Any]],
    coordinate_values: dict[str, float],
    joint_properties: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """计算显式 Coordinate rates（qdot）到父 Frame 空间速度的雅可比；不冒充 Simbody H_FM。"""
    motion = compose_opensim_native_joint_motion(
        joint_type, coordinates, coordinate_values, joint_properties
    )
    transform = motion["homogeneous_matrix_4x4"]
    column_count = len(coordinates)
    jacobian = [[0.0 for _ in range(column_count)] for _ in range(6)]

    def set_column(index: int, angular: list[float], linear: list[float]) -> None:
        for axis in range(3):
            jacobian[axis][index] = float(angular[axis])
            jacobian[axis + 3][index] = float(linear[axis])

    zero = [0.0, 0.0, 0.0]
    if joint_type == "WeldJoint":
        speed_convention = "no_generalized_speeds"
    elif joint_type == "PinJoint":
        set_column(0, [0.0, 0.0, 1.0], zero)
        speed_convention = "coordinate_rates"
    elif joint_type == "SliderJoint":
        set_column(0, zero, [1.0, 0.0, 0.0])
        speed_convention = "coordinate_rates"
    elif joint_type == "PlanarJoint":
        set_column(0, [0.0, 0.0, 1.0], zero)
        set_column(1, zero, [1.0, 0.0, 0.0])
        set_column(2, zero, [0.0, 1.0, 0.0])
        speed_convention = "coordinate_rates"
    elif joint_type == "UniversalJoint":
        set_column(0, [1.0, 0.0, 0.0], zero)
        set_column(1, [transform[row][1] for row in range(3)], zero)
        speed_convention = "coordinate_rates"
    elif joint_type == "GimbalJoint":
        names = [item["name"] for item in coordinates]
        q0, q1 = (float(coordinate_values[name]) for name in names[:2])
        set_column(0, [1.0, 0.0, 0.0], zero)
        set_column(1, [0.0, math.cos(q0), math.sin(q0)], zero)
        set_column(2, [
            math.sin(q1), -math.sin(q0) * math.cos(q1),
            math.cos(q0) * math.cos(q1),
        ], zero)
        speed_convention = "coordinate_rates"
    elif joint_type in ("BallJoint", "FreeJoint", "EllipsoidJoint"):
        names = [item["name"] for item in coordinates]
        q0, q1 = (float(coordinate_values[name]) for name in names[:2])
        # body-fixed XYZ rates expressed as spatial angular velocity in F:
        # e_x, Rx(q0)e_y, Rx(q0)Ry(q1)e_z.
        angular_axes = [
            [1.0, 0.0, 0.0],
            [0.0, math.cos(q0), math.sin(q0)],
            [math.sin(q1), -math.sin(q0) * math.cos(q1),
             math.cos(q0) * math.cos(q1)],
        ]
        if joint_type in ("BallJoint", "FreeJoint"):
            for axis, angular in enumerate(angular_axes):
                set_column(axis, angular, zero)
            if joint_type == "FreeJoint":
                for axis in range(3):
                    linear = [0.0, 0.0, 0.0]
                    linear[axis] = 1.0
                    set_column(axis + 3, zero, linear)
            speed_convention = "spatial_velocity_in_parent_frame"
        else:
            properties = joint_properties or {}
            radii = properties.get("radii_x_y_z")
            mirror_axis = properties.get("mirror_axis")
            signs = [-1.0 if mirror_axis == axis else 1.0
                     for axis in ("x", "y", "z")]
            determinant_sign = -1.0 if mirror_axis else 1.0
            # 对 n=Rx(q0)Ry(q1)e_z 直接求导，p=S*diag(a,b,c)*n。
            # 这样各向异性半轴的缩放次序明确，不把椭球面误当球面。
            dn_dq = [
                [0.0, -math.cos(q0) * math.cos(q1),
                 -math.sin(q0) * math.cos(q1)],
                [math.cos(q1), math.sin(q0) * math.sin(q1),
                 -math.cos(q0) * math.sin(q1)],
                [0.0, 0.0, 0.0],
            ]
            for axis, angular_unmirrored in enumerate(angular_axes):
                angular = [
                    determinant_sign * signs[i] * angular_unmirrored[i]
                    for i in range(3)
                ] if mirror_axis else angular_unmirrored
                linear = [
                    signs[i] * float(radii[i]) * dn_dq[axis][i]
                    for i in range(3)
                ]
                set_column(axis, angular, linear)
            speed_convention = "angular_velocity_in_parent_frame_with_ellipsoid_surface_coupling"
    else:
        raise ValueError(f"原生 Joint 类型 {joint_type} 尚无速度雅可比实现")

    return {
        "spatial_velocity_jacobian_6xn": jacobian,
        "row_order": ["angular_x", "angular_y", "angular_z", "linear_x", "linear_y", "linear_z"],
        "column_order": [item.get("name") for item in coordinates],
        "speed_convention": speed_convention,
        "jacobian_semantics": "coordinate_rate_qdot_to_parent_frame_spatial_velocity",
        "input_rate_convention": "OpenSim Coordinate rates qdot",
        "simbody_generalized_speed_H_FM": (
            "not_equivalent_without_N_q_mapping"
            if speed_convention in (
                "spatial_velocity_in_parent_frame",
                "angular_velocity_in_parent_frame_with_ellipsoid_surface_coupling",
            )
            else "requires_official_runtime_confirmation"
        ),
        "coordinate_rate_mapping": (
            "identity" if speed_convention in ("coordinate_rates", "no_generalized_speeds")
            else "requires_nontrivial_N_q_mapping"
        ),
        "jacobian_time_derivative": "not_implemented",
        "transform_source": motion["execution"],
        "execution": "native_opensim_mobilizer_spatial_velocity_jacobian",
    }


def build_opensim_joint_body_transforms(
    structure: dict[str, Any],
    coordinate_values: dict[str, float],
) -> dict[str, dict[str, Any]]:
    """Evaluate supported CustomJoint coordinates and assemble Body-to-Body transforms."""
    body_names = {
        item["name"] for item in structure.get("body_names", [])
        if isinstance(item, dict) and item.get("name")
    }
    joints = structure.get("joints")
    body_frames = structure.get("body_frames", {})
    graph = structure.get("body_joint_graph", {})
    if not body_names or not isinstance(joints, list):
        raise ValueError("OpenSim 结构缺少 Body 或 Joint 数据")
    if graph.get("status") != "passed":
        raise ValueError("OpenSim Body 关节图未完全通过审计")
    declared_coordinates: dict[str, dict[str, Any]] = {}
    duplicate_coordinates: set[str] = set()
    for joint in joints:
        for coordinate in joint.get("coordinates", []):
            coordinate_name = coordinate.get("name")
            if not coordinate_name:
                raise ValueError(f"Joint {joint.get('name')} 存在未命名 Coordinate")
            if coordinate_name in declared_coordinates:
                duplicate_coordinates.add(coordinate_name)
            declared_coordinates[coordinate_name] = coordinate
    if duplicate_coordinates:
        raise ValueError(f"Coordinate 名称重复，无法安全绑定状态：{sorted(duplicate_coordinates)}")
    unknown_values = set(coordinate_values) - set(declared_coordinates)
    if unknown_values:
        raise ValueError(f"输入包含模型未声明的 Coordinate：{sorted(unknown_values)}")
    validated_values: dict[str, float] = {}
    for coordinate_name, value in coordinate_values.items():
        validated = validate_coordinate_state(declared_coordinates[coordinate_name], value)
        validated_values[coordinate_name] = validated["value"]

    results: dict[str, dict[str, Any]] = {}
    for joint in joints:
        name = joint.get("name")
        joint_type = joint.get("joint_type")
        parent_socket = joint.get("parent_frame_socket")
        child_socket = joint.get("child_frame_socket")
        if not parent_socket or not child_socket:
            raise ValueError(f"Joint {name} 缺少父/子 Frame Socket")
        parent = resolve_opensim_frame_transform(
            parent_socket, body_names, joints, body_frames
        )
        child = resolve_opensim_frame_transform(
            child_socket, body_names, joints, body_frames
        )
        if joint_type == "CustomJoint":
            evaluated = evaluate_spatial_transform_axes(
                joint.get("spatial_transform_axes", []), validated_values
            )
            mobilizer = compose_opensim_spatial_transform(evaluated)
            velocity_jacobian = compute_opensim_custom_joint_velocity_jacobian(
                evaluated, joint.get("coordinates", [])
            )
        else:
            mobilizer = compose_opensim_native_joint_motion(
                joint_type, joint.get("coordinates", []), validated_values,
                joint.get("ellipsoid_properties")
            )
            velocity_jacobian = compute_opensim_native_joint_velocity_jacobian(
                joint_type, joint.get("coordinates", []), validated_values,
                joint.get("ellipsoid_properties")
            )
        composed = compose_opensim_joint_frame_transform(
            parent["body_to_frame"], mobilizer, child["body_to_frame"]
        )
        results[name] = {
            **composed,
            "parent_body": parent["body"],
            "child_body": child["body"],
            "parent_frame_chain": parent["chain"],
            "child_frame_chain": child["chain"],
            "coordinate_values": dict(validated_values),
            "spatial_velocity_jacobian_6xn": (
                velocity_jacobian["spatial_velocity_jacobian_6xn"]
                if velocity_jacobian is not None else None
            ),
            "spatial_velocity_jacobian_status": (
                "available_custom_spatial_transform"
                if joint_type == "CustomJoint"
                else "available_native_mobilizer"
            ),
            "generalized_speed_convention": (
                velocity_jacobian["speed_convention"]
                if velocity_jacobian is not None else None
            ),
            "execution": (
                "custom_joint_frame_and_spatial_transform_composition"
                if joint_type == "CustomJoint" else mobilizer["execution"]
            ),
        }
    return results


def compute_opensim_model_world_fk(
    structure: dict[str, Any],
    coordinate_values: dict[str, float],
    root_world_transforms: dict[str, list[list[float]]] | None = None,
) -> dict[str, Any]:
    """Run the supported XML→CustomJoint→Body-world-FK pipeline for an OpenSim model."""
    body_names = {
        item["name"] for item in structure.get("body_names", [])
        if isinstance(item, dict) and item.get("name")
    }
    graph = structure.get("body_joint_graph", {})
    joint_transforms = build_opensim_joint_body_transforms(structure, coordinate_values)
    world = compute_opensim_body_world_transforms(
        body_names, graph, joint_transforms, root_world_transforms
    )
    return {
        **world,
        "joint_body_transforms": joint_transforms,
        "coordinate_values": dict(coordinate_values),
        "pipeline": "osim_xml_to_custom_joint_to_body_world_fk",
        "supported_joint_types": ["CustomJoint", "WeldJoint", "PinJoint", "SliderJoint", "BallJoint", "FreeJoint", "EllipsoidJoint", "UniversalJoint", "GimbalJoint", "PlanarJoint"],
        "unsupported_joint_types": sorted({
            joint.get("joint_type") for joint in structure.get("joints", [])
            if joint.get("joint_type") not in ("CustomJoint", "WeldJoint", "PinJoint", "SliderJoint", "BallJoint", "FreeJoint", "EllipsoidJoint", "UniversalJoint", "GimbalJoint", "PlanarJoint")
        }),
    }


def compute_opensim_body_world_transforms(
    body_names: set[str],
    body_joint_graph: dict[str, Any],
    joint_transforms: dict[str, dict[str, Any]],
    root_world_transforms: dict[str, list[list[float]]] | None = None,
) -> dict[str, Any]:
    """Compute world Body transforms from an audited graph and explicit parent-to-child joint transforms."""
    edges = body_joint_graph.get("edges")
    if not isinstance(edges, list):
        raise ValueError("Body 关节图缺少 edges")
    if body_joint_graph.get("status") != "passed":
        raise ValueError("Body 关节图审计未完全通过（存在错误或未解析警告），拒绝执行世界 FK")
    parents_by_child: dict[str, set[str]] = {}
    for edge in edges:
        parent, child = edge.get("parent"), edge.get("child")
        joint = edge.get("joint")
        if not parent or child not in body_names or not joint:
            raise ValueError("Body 关节图包含未知 Body 或 Joint")
        parents_by_child.setdefault(child, set()).add(parent)
    if any(len(parents) != 1 for parents in parents_by_child.values()):
        raise ValueError("Body 存在多个父节点，拒绝执行世界 FK")
    identity = [[1.0, 0.0, 0.0, 0.0],
                [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 1.0]]
    world = {
        name: _validate_rigid_homogeneous_transform(matrix, f"root_world_transforms[{name}]")
        for name, matrix in (root_world_transforms or {}).items()
    }
    if any(name not in body_names for name in world):
        raise ValueError("根 Body 世界变换包含未知 Body")
    for body in body_names:
        if body not in parents_by_child:
            world.setdefault(body, [row[:] for row in identity])
    world["ground"] = [row[:] for row in identity]
    pending = list(edges)
    while pending:
        progressed = False
        remaining = []
        for edge in pending:
            parent, child, joint = edge["parent"], edge["child"], edge["joint"]
            if parent not in world:
                remaining.append(edge)
                continue
            transform = joint_transforms.get(joint)
            if transform is None:
                raise ValueError(f"Joint {joint} 缺少已验证的父子刚体变换")
            x_pc = _validate_rigid_homogeneous_transform(
                transform.get("body_transform_parent_to_child"),
                f"joint_transforms[{joint}]",
            )
            world[child] = _multiply_homogeneous_transforms(world[parent], x_pc)
            progressed = True
        if not progressed:
            raise ValueError("Body 关节图无法从根节点遍历，可能存在循环或断开的父链")
        pending = remaining
    return {
        "body_world_transforms": {name: world[name] for name in sorted(body_names) if name in world},
        "ground_world_transform": world["ground"],
        "execution": "world_forward_kinematics_from_explicit_joint_transforms",
        "joint_transform_source": "caller_supplied_parent_to_child_rigid_transforms",
        "frame_offsets_source": "already_included_in_joint_transforms",
    }


def opensim_offset_frame_transform(
    translation_raw: str | None,
    orientation_raw: str | None,
) -> dict[str, Any]:
    """Build X_parent_frame for PhysicalOffsetFrame's frame-fixed intrinsic XYZ angles."""
    def parse_vec3(raw: str | None, field: str) -> list[float]:
        if raw is None:
            return [0.0, 0.0, 0.0]
        try:
            values = [float(token) for token in raw.split()]
        except ValueError as exc:
            raise ValueError(f"{field} 包含非数值") from exc
        if len(values) != 3 or not all(math.isfinite(value) for value in values):
            raise ValueError(f"{field} 必须包含三个有限数值")
        return values

    translation = parse_vec3(translation_raw, "PhysicalOffsetFrame.translation")
    angles = parse_vec3(orientation_raw, "PhysicalOffsetFrame.orientation")
    rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    for axis, angle in zip(([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]), angles):
        rotation = _multiply_rotation_matrices(
            rotation, _axis_angle_rotation(axis, angle)
        )
    matrix = [
        [*rotation[0], translation[0]],
        [*rotation[1], translation[1]],
        [*rotation[2], translation[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]
    return {
        "homogeneous_matrix_4x4": matrix,
        "translation_m": translation,
        "orientation_rad": angles,
        "rotation_sequence": "intrinsic_frame_fixed_XYZ",
        "transform_convention": "X_parent_frame",
        "execution": "physical_offset_frame_transform",
    }


def resolve_opensim_frame_transform(
    socket: str,
    bodies: set[str],
    joints: list[dict[str, Any]],
    body_frames: dict[str, list[dict[str, Any]]] | None = None,
    visited: set[str] | None = None,
) -> dict[str, Any]:
    """Resolve a Body/Joint Frame socket and accumulate its transform from the owning Body."""
    visited = set() if visited is None else visited
    value = socket.strip()
    if value in visited:
        raise ValueError(f"Frame Socket 存在循环引用：{value}")
    visited.add(value)
    if value in ("/ground", "ground"):
        return {"body": "ground", "body_to_frame": _identity_homogeneous_transform(),
                "chain": [value]}
    parts = [part for part in value.split("/") if part]
    if len(parts) == 2 and parts[0] == "bodyset":
        if parts[1] not in bodies:
            raise ValueError(f"Frame Socket 引用不存在的 Body：{value}")
        return {"body": parts[1], "body_to_frame": _identity_homogeneous_transform(),
                "chain": [value]}
    frame = None
    if len(parts) == 3 and parts[0] == "bodyset":
        if parts[1] not in bodies:
            raise ValueError(f"Frame Socket 引用不存在的 Body：{value}")
        frame = next((item for item in (body_frames or {}).get(parts[1], [])
                      if item.get("name") == parts[2]), None)
    elif len(parts) == 3 and parts[0] == "jointset":
        joint = next((item for item in joints if item.get("name") == parts[1]), None)
        if joint is not None:
            frame = next((item for item in joint.get("frames", [])
                          if item.get("name") == parts[2]), None)
    if frame is None:
        raise ValueError(f"Frame Socket 路径无法解析：{value}")
    if frame.get("type") != "PhysicalOffsetFrame":
        raise ValueError(f"暂不支持非 PhysicalOffsetFrame：{value} ({frame.get('type')})")
    parent_socket = frame.get("socket_parent")
    if not parent_socket:
        raise ValueError(f"PhysicalOffsetFrame 缺少 socket_parent：{value}")
    parent = resolve_opensim_frame_transform(
        parent_socket, bodies, joints, body_frames, visited
    )
    offset = frame.get("offset_transform")
    if not isinstance(offset, dict):
        offset = opensim_offset_frame_transform(
            frame.get("translation_raw"), frame.get("orientation_raw")
        )
    local = _validate_rigid_homogeneous_transform(
        offset.get("homogeneous_matrix_4x4"), f"Frame {value}"
    )
    return {
        "body": parent["body"],
        "body_to_frame": _multiply_homogeneous_transforms(parent["body_to_frame"], local),
        "chain": [value, *parent["chain"]],
    }


def _identity_homogeneous_transform() -> list[list[float]]:
    return [[1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0]]


def parse_opensim_structure(model_path: Path) -> dict[str, Any]:
    """Export raw OpenSim body/joint/frame/coordinate topology without anatomical inference."""
    try:
        root = ET.parse(model_path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"无法读取 OpenSim 模型 XML：{exc}") from exc

    body_sets = [element for element in root.iter() if local_name(element.tag) == "BodySet"]
    joint_sets = [element for element in root.iter() if local_name(element.tag) == "JointSet"]
    if len(body_sets) != 1:
        raise ValueError(f"模型必须且只能包含一个 BodySet，实际 {len(body_sets)} 个")
    if len(joint_sets) != 1:
        raise ValueError(f"模型必须且只能包含一个 JointSet，实际 {len(joint_sets)} 个")

    body_objects = direct_child(body_sets[0], "objects")
    joint_objects = direct_child(joint_sets[0], "objects")
    if body_objects is None or joint_objects is None:
        raise ValueError("OpenSim BodySet 或 JointSet 缺少 objects 容器")

    bodies = []
    body_frames: dict[str, list[dict[str, Any]]] = {}
    body_names: set[str] = set()
    for body in list(body_objects):
        if local_name(body.tag) != "Body":
            continue
        name = body.attrib.get("name", "").strip()
        if not name or name in body_names:
            raise ValueError("OpenSim Body 名称为空或重复")
        body_names.add(name)
        bodies.append({"name": name, "source_type": local_name(body.tag)})
        body_frames[name] = [{
            "name": frame.attrib.get("name"),
            "type": local_name(frame.tag),
            "socket_parent": optional_text(frame, "socket_parent"),
            "translation_raw": optional_text(frame, "translation"),
            "orientation_raw": optional_text(frame, "orientation"),
            "offset_transform": (
                opensim_offset_frame_transform(
                    optional_text(frame, "translation"), optional_text(frame, "orientation")
                ) if local_name(frame.tag) == "PhysicalOffsetFrame" else None
            ),
        } for frame in body.iter()
            if frame is not body and local_name(frame.tag).endswith("Frame")]

    joints = []
    joint_names: set[str] = set()
    for joint in list(joint_objects):
        joint_type = local_name(joint.tag)
        if not joint_type.endswith("Joint"):
            continue
        name = joint.attrib.get("name", "").strip()
        if not name or name in joint_names:
            raise ValueError("OpenSim Joint 名称为空或重复")
        joint_names.add(name)

        frames = []
        for frame in joint.iter():
            frame_type = local_name(frame.tag)
            if frame is joint or not frame_type.endswith("Frame"):
                continue
            frames.append({
                "name": frame.attrib.get("name"),
                "type": frame_type,
                "socket_parent": optional_text(frame, "socket_parent"),
                "translation_raw": optional_text(frame, "translation"),
                "orientation_raw": optional_text(frame, "orientation"),
                "offset_transform": (
                    opensim_offset_frame_transform(
                        optional_text(frame, "translation"), optional_text(frame, "orientation")
                    ) if frame_type == "PhysicalOffsetFrame" else None
                ),
            })

        spatial_transform_axes = []
        for axis in joint.iter():
            if local_name(axis.tag) != "TransformAxis":
                continue
            function = direct_child(axis, "function")
            function_node = list(function)[0] if function is not None and len(function) > 0 else None
            axis_name = axis.attrib.get("name")
            axis_kind = (
                "rotational" if (axis_name or "").startswith("rotation") else
                "translational" if (axis_name or "").startswith("translation") else
                "unclassified"
            )
            coordinates_raw = optional_text(axis, "coordinates")
            function_definition, function_origin = resolve_transform_axis_function(
                function_node, coordinates_raw
            )
            spatial_transform_axes.append({
                "name": axis_name,
                "axis_kind": axis_kind,
                "output_unit": (
                    "radian" if axis_kind == "rotational" else
                    "meter" if axis_kind == "translational" else None
                ),
                "coordinates_raw": coordinates_raw,
                "axis_raw": optional_text(axis, "axis"),
                "function_type": local_name(function_node.tag) if function_node is not None else None,
                "function_definition": function_definition,
                "function_origin": function_origin,
                "function_xml": (
                    ET.tostring(function_node, encoding="unicode")
                    if function_node is not None else None
                ),
                "review_status": "candidate",
            })

        coordinates = []
        for coordinate in joint.iter():
            if local_name(coordinate.tag) != "Coordinate":
                continue
            motion_type_raw = optional_text(coordinate, "motion_type")
            motion_type = motion_type_raw or "rotational"
            unit_status = (
                "radian" if motion_type == "rotational" else
                "meter" if motion_type == "translational" else
                "unresolved_invalid_motion_type"
            )
            default_value_raw = optional_text(coordinate, "default_value")
            default_speed_raw = optional_text(coordinate, "default_speed_value")
            range_raw = optional_text(coordinate, "range")
            clamped_raw = optional_text(coordinate, "clamped")
            locked_raw = optional_text(coordinate, "locked")
            default_value, default_value_error = parse_coordinate_scalar(default_value_raw, "default_value")
            default_speed, default_speed_error = parse_coordinate_scalar(default_speed_raw, "default_speed_value")
            coordinate_range, range_error = parse_coordinate_range(range_raw)
            clamped, clamped_error = parse_coordinate_boolean(clamped_raw, "clamped")
            locked, locked_error = parse_coordinate_boolean(locked_raw, "locked")
            coordinate_issues = [
                issue for issue in (
                    default_value_error, default_speed_error, range_error,
                    clamped_error, locked_error,
                ) if issue
            ]
            if (clamped is True and default_value is not None and coordinate_range is not None
                    and not coordinate_range[0] <= default_value <= coordinate_range[1]):
                coordinate_issues.append("clamped Coordinate 的 default_value 超出显式 range")
            coordinates.append({
                "name": coordinate.attrib.get("name"),
                "motion_type_raw": motion_type_raw,
                "motion_type_effective": motion_type,
                "motion_type_defaulted": motion_type_raw is None,
                "value_unit": unit_status,
                "speed_unit": (
                    "radian_per_second" if motion_type == "rotational" else
                    "meter_per_second" if motion_type == "translational" else None
                ),
                "default_value_raw": default_value_raw,
                "default_value": default_value,
                "default_speed_value_raw": default_speed_raw,
                "default_speed_value": default_speed,
                "range_raw": range_raw,
                "range": coordinate_range,
                "clamped_raw": clamped_raw,
                "clamped": clamped,
                "locked_raw": locked_raw,
                "locked": locked,
                "validation_issues": coordinate_issues,
                "prescribed_function_xml": (
                    ET.tostring(list(direct_child(coordinate, "prescribed_function"))[0], encoding="unicode")
                    if direct_child(coordinate, "prescribed_function") is not None
                    and len(direct_child(coordinate, "prescribed_function")) > 0 else None
                ),
                "unit_status": unit_status,
            })

        ellipsoid_radii_raw = optional_text(joint, "radii_x_y_z")
        ellipsoid_radii = None
        if ellipsoid_radii_raw is not None:
            try:
                ellipsoid_radii = [float(token) for token in ellipsoid_radii_raw.split()]
            except ValueError:
                ellipsoid_radii = None
        ellipsoid_properties = {
            "radii_x_y_z_raw": ellipsoid_radii_raw,
            "radii_x_y_z": ellipsoid_radii,
            "mirror_axis": optional_text(joint, "mirror_axis"),
        }

        spatial_transform_audit = (
            validate_spatial_transform_layout(spatial_transform_axes)
            if joint_type == "CustomJoint" else
            {"status": "not_applicable", "issues": [],
             "execution": "static_layout_audit_only",
             "transform_composition": "not_implemented"}
        )
        joints.append({
            "name": name,
            "spatial_transform_audit": spatial_transform_audit,
            "joint_type": joint_type,
            "parent_frame_socket": optional_text(joint, "socket_parent_frame"),
            "child_frame_socket": optional_text(joint, "socket_child_frame"),
            "frames": frames,
            "coordinates": coordinates,
            "spatial_transform_axes": spatial_transform_axes,
            "ellipsoid_properties": ellipsoid_properties,
            "review_status": "candidate",
            "anatomical_mapping": None,
        })

    if not bodies:
        raise ValueError("OpenSim BodySet 中没有 Body")

    # 结构审计只验证可明确解析的本地引用；未知 socket 形式保留为 warning，
    # 不擅自把外部 Frame 或组件路径解释成刚体映射。
    issues: list[dict[str, str]] = []
    body_set = set(body_names)
    coordinate_names: set[str] = set()
    duplicate_coordinates: set[str] = set()
    for joint in joints:
        for coordinate in joint["coordinates"]:
            coordinate_name = coordinate.get("name")
            for detail in coordinate.get("validation_issues", []):
                issues.append({"severity": "error", "code": "coordinate_value_invalid",
                               "joint": joint["name"],
                               "detail": f"Coordinate {coordinate_name or '<unnamed>'}: {detail}"})
            if not coordinate_name:
                issues.append({"severity": "error", "code": "coordinate_name_missing",
                               "joint": joint["name"], "detail": "Coordinate 缺少 name"})
                continue
            if coordinate.get("motion_type_effective") not in ("rotational", "translational"):
                issues.append({"severity": "error", "code": "coordinate_motion_type_invalid",
                               "joint": joint["name"],
                               "detail": f"Coordinate {coordinate_name} 的 motion_type 无法识别"})
            if coordinate_name in coordinate_names:
                duplicate_coordinates.add(coordinate_name)
            coordinate_names.add(coordinate_name)

    for name in sorted(duplicate_coordinates):
        issues.append({"severity": "warning", "code": "coordinate_name_duplicate",
                       "joint": "*", "detail": f"模型中存在重复 Coordinate 名称：{name}"})

    def check_socket(socket: str | None, joint_name: str, field: str) -> None:
        if not socket:
            issues.append({"severity": "warning", "code": "socket_missing",
                           "joint": joint_name, "detail": f"{field} 未提供"})
            return
        value = socket.strip()
        if value in ("/ground", "ground"):
            return
        parts = [part for part in value.split("/") if part]
        if len(parts) >= 2 and parts[0] == "bodyset":
            if parts[1] not in body_set:
                issues.append({"severity": "error", "code": "body_socket_unresolved",
                               "joint": joint_name, "detail": f"{field} 引用了不存在的 Body：{value}"})
            return
        if len(parts) >= 2 and parts[0] == "jointset":
            if parts[1] not in joint_names:
                issues.append({"severity": "error", "code": "joint_socket_unresolved",
                               "joint": joint_name, "detail": f"{field} 引用了不存在的 Joint：{value}"})
            return
        issues.append({"severity": "warning", "code": "socket_path_unclassified",
                       "joint": joint_name, "detail": f"{field} 使用未分类的组件路径：{value}"})

    known_coordinates = coordinate_names
    for joint in joints:
        if joint["joint_type"] == "CustomJoint":
            for axis_issue in joint["spatial_transform_audit"].get("issues", []):
                issues.append({
                    "severity": axis_issue["severity"],
                    "code": axis_issue["code"],
                    "joint": joint["name"],
                    "detail": axis_issue["detail"],
                })
        check_socket(joint["parent_frame_socket"], joint["name"], "socket_parent_frame")
        check_socket(joint["child_frame_socket"], joint["name"], "socket_child_frame")
        for axis in joint["spatial_transform_axes"]:
            definition = axis.get("function_definition")
            if definition is None:
                issues.append({"severity": "warning", "code": "transform_function_missing",
                               "joint": joint["name"],
                               "detail": f"TransformAxis {axis.get('name')} 缺少可解析 function"})
            elif definition.get("evaluator_status") != "supported":
                issues.append({"severity": "warning", "code": "transform_function_unsupported",
                               "joint": joint["name"],
                               "detail": f"TransformAxis {axis.get('name')} 的函数 {definition.get('type')} 需由 OpenSim 运行时求值"})
            raw_references = axis.get("coordinates_raw") or ""
            references = [token for token in raw_references.replace(",", " ").split() if token]
            for reference in references:
                if reference not in known_coordinates:
                    issues.append({"severity": "error", "code": "transform_coordinate_unresolved",
                                   "joint": joint["name"],
                                   "detail": f"TransformAxis {axis.get('name')} 引用了未定义坐标：{reference}"})

    body_joint_graph = audit_opensim_joint_body_graph(body_set, joints, body_frames)
    issues.extend(body_joint_graph["issues"])
    error_count = sum(issue["severity"] == "error" for issue in issues)
    warning_count = sum(issue["severity"] == "warning" for issue in issues)
    return {
        "schema_version": 1,
        "model_file": model_path.name,
        "body_names": bodies,
        "joint_count": len(joints),
        "joints": joints,
        "body_frames": body_frames,
        "body_joint_graph": body_joint_graph,
        "structure_audit": {
            "status": "errors" if error_count else ("warnings" if warning_count else "passed"),
            "error_count": error_count,
            "warning_count": warning_count,
            "issues": issues,
            "checks": [
                "BodySet / JointSet 名称唯一性",
                "父子 Body / Joint socket 可解析性（已识别路径）",
                "TransformAxis Coordinate 引用存在性",
                "Coordinate 名称缺失与重复检查",
            ],
        },
        "review_status": "candidate",
        "mapping_policy": "保留 OpenSim 原始 socket 与坐标定义；不推断 MHR 或解剖学关节映射",
    }


def build_profile(args: argparse.Namespace) -> dict[str, Any]:
    model_path = Path(args.model).resolve()
    segments = parse_opensim_bodies(model_path)
    retrieved = args.retrieved_at or date.today().isoformat()
    try:
        date.fromisoformat(retrieved)
    except ValueError as exc:
        raise ValueError("retrieved-at 必须使用 YYYY-MM-DD 日期") from exc
    parsed_url = urlparse(args.source_url)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise ValueError("source-url 必须是有效的 HTTP(S) URL")
    common_source = {
        "evidence_kind": "open_dataset",
        "title": args.source_title,
        "publisher_or_author": args.source_author,
        "version_or_publication_date": args.source_version,
        "url": args.source_url,
        "locator": f"{model_path.name}; OpenSim BodySet",
        "license_or_terms": args.license,
        "retrieved_at": retrieved,
        "method_or_derivation": "直接读取 OpenSim Body 的 mass、mass_center 与质心处 inertia；未重新估计或外推",
        "sample_description": args.sample_description
    }
    for segment in segments:
        segment["source"] = {
            **common_source,
            "locator": f"{model_path.name}; Body name={segment.pop('source_locator')}"
        }
    return {
        "schema_version": 1,
        "profile_id": args.profile_id or model_path.stem,
        "profile_label": args.profile_label or f"OpenSim 导入候选档案：{model_path.stem}",
        "reference_population": args.reference_population,
        "reference_body_mass_kg": args.reference_body_mass_kg,
        "reference_stature_m": args.reference_stature_m,
        "coverage": args.coverage,
        "segments": segments,
        "profile_source": {
            **common_source,
            "locator": f"{model_path.name}; BodySet"
        },
        "review_status": "candidate",
        "reviewer": None
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="将 OpenSim .osim 刚体质量属性导出为待审核的人体参数 JSON。"
    )
    parser.add_argument("--model", required=True, help="输入 .osim 文件路径")
    parser.add_argument("--output", required=True, help="输出人体参数档案 JSON 文件路径")
    parser.add_argument("--structure-output", help="可选：另行输出 OpenSim Body/Joint/Frame/Coordinate 结构 JSON")
    parser.add_argument("--profile-id")
    parser.add_argument("--profile-label")
    parser.add_argument("--reference-population", required=True,
                        help="来源模型所代表的人群说明；不得猜测")
    parser.add_argument("--reference-body-mass-kg", type=float)
    parser.add_argument("--reference-stature-m", type=float)
    parser.add_argument("--coverage", choices=("partial_body", "full_body"),
                        default="partial_body")
    parser.add_argument("--source-title", required=True)
    parser.add_argument("--source-author", required=True)
    parser.add_argument("--source-version", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--retrieved-at")
    parser.add_argument("--sample-description", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        profile = build_profile(args)
        structure_audit_failed = False
        if args.structure_output:
            structure = parse_opensim_structure(Path(args.model).resolve())
            structure_output = Path(args.structure_output)
            structure_output.parent.mkdir(parents=True, exist_ok=True)
            structure_output.write_text(json.dumps(structure, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
            audit = structure["structure_audit"]
            structure_audit_failed = audit["error_count"] > 0
            print(f"已导出 {structure['joint_count']} 个待审核关节结构：{structure_output}")
            print(f"结构引用审计：{audit['status']}；错误 {audit['error_count']} 项；警告 {audit['warning_count']} 项")
            for issue in audit["issues"]:
                print(f"[{issue['severity']}] {issue['code']} / {issue['joint']}: {issue['detail']}")
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
        print(f"已导出 {len(profile['segments'])} 个候选刚体分段：{output}")
        print("注意：输出仍为 candidate，必须审核群体适用性、关节映射和坐标系后才能用于动力学。")
        if structure_audit_failed:
            print("结构引用审计存在错误：已保留诊断 JSON，但命令以退出码 3 结束，禁止将该结构视为可用输入。", file=sys.stderr)
            return 3
        return 0
    except (OSError, ValueError) as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
