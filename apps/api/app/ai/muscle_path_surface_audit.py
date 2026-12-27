"""对肌肉折线路径执行骨骼表面相交与采样间隙审计。

本模块只报告几何证据，不移动路径、不推断组织内外方向，也不构成连续曲线接触证明。
"""
from __future__ import annotations

import math

from app.ai.surface_bvh import TriangleMeshBVH, closest_point_on_bvh, segment_bvh_intersection
from app.ai.surface_collision import SurfaceGeometryError, _vec3
from app.ai.surface_topology import classify_points_against_surface_components


class MusclePathSurfaceAuditError(ValueError):
    """当肌肉路径表面审计输入无效时抛出。"""


def audit_muscle_path_against_bone_surface(
    path_points_m,
    bone_bvh: TriangleMeshBVH,
    *,
    minimum_clearance_m: float = 0.005,
    sample_spacing_m: float = 0.002,
    max_pair_checks: int = 2_000_000,
) -> dict:
    """审计折线路径与骨骼三角表面的相交情况及采样点最近距离。

    每个折线段执行精确线段/三角网格相交查询；同时按最大采样间距
    沿路径采样并查询 BVH 最近点。对每个折线控制点执行封闭流形、
    自交与广义绕数分类。只有所有控制点均位于每个连通分量外部，
    且所有路径段均未命中表面时，才通过折线路径非穿透检查。
    采样距离不能证明采样点之间的连续最小间隙，报告会明确标记这一限制。
    """
    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise MusclePathSurfaceAuditError("bone_bvh must be a validated TriangleMeshBVH")
    if not isinstance(path_points_m, (list, tuple)) or not 2 <= len(path_points_m) <= 34:
        raise MusclePathSurfaceAuditError("path_points_m must contain 2 to 34 points")

    def bounded_scalar(value, label, lower, upper):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise MusclePathSurfaceAuditError(f"{label} must be finite and within its allowed range")
        try:
            number = float(value)
        except (OverflowError, ValueError):
            raise MusclePathSurfaceAuditError(f"{label} must be finite and within its allowed range") from None
        if not math.isfinite(number) or not lower <= number <= upper:
            raise MusclePathSurfaceAuditError(f"{label} must be finite and within its allowed range")
        return number

    clearance = bounded_scalar(minimum_clearance_m, "minimum_clearance_m", 0.0, 1.0)
    spacing = bounded_scalar(sample_spacing_m, "sample_spacing_m", 0.0001, 0.25)
    if isinstance(max_pair_checks, bool) or not isinstance(max_pair_checks, int) or not 1 <= max_pair_checks <= 2_000_000:
        raise MusclePathSurfaceAuditError("max_pair_checks must be an integer from 1 to 2000000")
    try:
        points = tuple(_vec3(point, f"path_points_m[{index}]") for index, point in enumerate(path_points_m))
    except SurfaceGeometryError as exc:
        raise MusclePathSurfaceAuditError(str(exc)) from exc

    segment_lengths = []
    interval_counts = []
    total_length = 0.0
    total_intervals = 0
    for index in range(len(points) - 1):
        length = math.sqrt(sum((points[index + 1][axis] - points[index][axis]) ** 2 for axis in range(3)))
        if not math.isfinite(length) or length <= 1e-12:
            raise MusclePathSurfaceAuditError(f"path segment {index} must have distinct finite endpoints")
        total_length += length
        if not math.isfinite(total_length) or total_length > 1000.0:
            raise MusclePathSurfaceAuditError("total path length exceeds the 1000 meter sandbox bound")
        intervals = max(1, math.ceil(length / spacing))
        segment_lengths.append(length)
        interval_counts.append(intervals)
        total_intervals += intervals
    sample_count = 1 + total_intervals
    if sample_count > 20000:
        raise MusclePathSurfaceAuditError("requested path sampling exceeds the 20000 sample sandbox limit")

    intersections = []
    for segment_index in range(len(points) - 1):
        try:
            hit = segment_bvh_intersection(bone_bvh, points[segment_index], points[segment_index + 1])
        except SurfaceGeometryError as exc:
            raise MusclePathSurfaceAuditError(str(exc)) from exc
        if hit is not None:
            intersections.append({
                "segment_index": segment_index,
                "face_index": hit["face_index"],
                "fraction": hit["fraction"],
                "point_m": hit["point_m"],
            })

    # Classify each polyline control point against every independently
    # audited closed component. This deliberately does not infer a union,
    # cavity, or anatomical tissue-side relationship between components.
    try:
        batch_classification = classify_points_against_surface_components(
            bone_bvh.surface,
            points,
            max_pair_checks=max_pair_checks,
        )
    except SurfaceGeometryError as exc:
        raise MusclePathSurfaceAuditError(str(exc)) from exc
    point_classifications = [
        {
            "point_index": point_index,
            "status": classification["status"],
            "classification": classification["classification"],
            "component_results": classification.get("component_results", []),
            "reason": classification.get("reason"),
        }
        for point_index, classification in enumerate(
            batch_classification["point_results"]
        )
    ]

    all_components_outside = (
        len(point_classifications) == len(points)
        and all(
            item["status"] == "classified_per_component"
            and bool(item["component_results"])
            and all(component["classification"] == "outside"
                    for component in item["component_results"])
            for item in point_classifications
        )
    )
    any_component_inside = any(
        component["classification"] == "inside"
        for item in point_classifications
        for component in item["component_results"]
    )
    any_boundary = any(item["status"] == "boundary" for item in point_classifications)
    point_classification_ineligible = any(item["status"] == "ineligible" for item in point_classifications)

    if intersections or any_boundary:
        surface_side_status = "surface_intersection_or_boundary_contact"
    elif any_component_inside:
        surface_side_status = "path_point_inside_bone_component"
    elif all_components_outside and not intersections:
        surface_side_status = "proven_outside_all_checked_components"
    elif point_classification_ineligible:
        surface_side_status = "ineligible_mesh_or_intersection_audit"
    else:
        surface_side_status = "indeterminate"

    passes_nonpenetration = (
        surface_side_status == "proven_outside_all_checked_components"
        and len(point_classifications) == len(points)
    )

    samples = []
    minimum_sampled_distance = math.inf
    segment_clearance_lower_bounds = []
    for segment_index, intervals in enumerate(interval_counts):
        start = points[segment_index]
        end = points[segment_index + 1]
        segment_minimum_sampled_distance = math.inf
        for step in range(intervals + 1):
            fraction = step / intervals
            point = tuple(start[axis] + (end[axis] - start[axis]) * fraction for axis in range(3))
            try:
                nearest = closest_point_on_bvh(bone_bvh, point)
            except SurfaceGeometryError as exc:
                raise MusclePathSurfaceAuditError(str(exc)) from exc
            if nearest is None:
                raise MusclePathSurfaceAuditError("bone BVH contains no queryable surface")
            distance = nearest["distance_m"]
            minimum_sampled_distance = min(minimum_sampled_distance, distance)
            segment_minimum_sampled_distance = min(segment_minimum_sampled_distance, distance)
            # Shared polyline vertices are queried for each adjacent segment's
            # bound, but appear only once in the public sample list.
            if segment_index > 0 and step == 0:
                continue
            samples.append({
                "segment_index": segment_index,
                "fraction": fraction,
                "point_m": list(point),
                "nearest_bone_face_index": nearest["face_index"],
                "nearest_bone_point_m": nearest["point_m"],
                "distance_m": distance,
                "below_minimum_clearance": distance < clearance,
            })
        # Distance to a fixed surface is 1-Lipschitz. Every point on a
        # uniformly sampled segment is at most half one sample interval from
        # its nearest sample, so this is a conservative continuous lower bound.
        actual_sample_interval_m = segment_lengths[segment_index] / intervals
        segment_clearance_lower_bounds.append(
            max(0.0, segment_minimum_sampled_distance - actual_sample_interval_m / 2.0)
        )

    violations = [sample for sample in samples if sample["below_minimum_clearance"]]
    continuous_clearance_lower_bound = min(segment_clearance_lower_bounds)
    if intersections:
        continuous_clearance_status = "intersection_detected"
        continuous_clearance_lower_bound = 0.0
    elif violations:
        continuous_clearance_status = "sampled_clearance_violation"
    elif continuous_clearance_lower_bound >= clearance:
        continuous_clearance_status = "proven_clearance"
    else:
        continuous_clearance_status = "indeterminate"
    return {
        "status": "sandbox_geometric_audit",
        "path_length_m": total_length,
        "minimum_clearance_m": clearance,
        "maximum_sample_spacing_m": spacing,
        "sample_count": len(samples),
        "minimum_sampled_distance_m": minimum_sampled_distance,
        "continuous_clearance_lower_bound_m": continuous_clearance_lower_bound,
        "continuous_clearance_status": continuous_clearance_status,
        "continuous_clearance_scope": "unsigned_distance_to_surface_only",
        "passes_continuous_clearance_check": continuous_clearance_status == "proven_clearance",
        # 表面间隙不等于实体内外侧判断，不能作为无穿透证明。
        "surface_side_status": surface_side_status,
        "passes_nonpenetration_check": passes_nonpenetration,
        "path_point_classifications": point_classifications,
        "surface_audit_reused_for_path_points": batch_classification["audit_reused_for_all_points"],
        "intersection_count": len(intersections),
        "intersections": intersections,
        "below_clearance_sample_count": len(violations),
        "below_clearance_samples": violations,
        "passes_sampled_checks": not intersections and not violations,
        "limitations": [
            "线段/三角形相交检查针对输入折线段和当前骨骼网格，不代表肌肉具有真实横截面或体积。",
            "连续间隙下界使用距离函数的 1-Lipschitz 性质及每段实际采样间隔的一半构造；该证明仅针对到三角表面的无符号距离。",
            "非穿透检查只针对输入折线相对于通过封闭定向流形与自交审计的每个网格连通分量；不推断分量并集、嵌套空腔或组织侧别。",
            "路径控制点逐分量均为外部且所有线段未检测到表面命中时，才报告当前折线相对于已检查网格的非穿透通过；这不证明具有体积的肌肉组织不会穿透。",
            "未推断骨骼表面内外方向、组织侧别、接触力、滑移或肌腱包裹路径。",
            "输入网格和路径必须处于同一米制模型坐标系，且应来自独立审核的数据来源。",
            "通过本审计仅表示当前折线在指定采样设置下未发现相交或间隙违规，不代表解剖学真实性。",
        ],
    }
