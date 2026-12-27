"""稳健三角形对分离轴筛查。

该模块判断两个非退化三角形的几何集合是否分离或接触。
容差带内的微小间隙返回 indeterminate；共享拓扑特征的额外重叠
归属问题不在本模块范围内，调用方不得直接据此通过整网格自交审计。
"""
from __future__ import annotations

import math

from app.ai.surface_collision import SurfaceGeometryError, TriangleMeshSurface


def _sub(left, right):
    return tuple(left[axis] - right[axis] for axis in range(3))


def _cross(left, right):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _dot(left, right):
    return sum(left[axis] * right[axis] for axis in range(3))


def _length(vector):
    return math.sqrt(_dot(vector, vector))


def classify_triangle_pair(
    surface: TriangleMeshSurface,
    first_face_index: int,
    second_face_index: int,
    *,
    absolute_tolerance_m: float = 1e-12,
    relative_tolerance: float = 1e-10,
) -> dict:
    """用三维分离轴定理筛查一对三角形。

    status 为 separated、intersecting 或 indeterminate。
    intersecting 包含边/点接触；它不表示有正面积穿透。
    退化或严重病态的三角形对返回 indeterminate。
    若两个面共享顶点/边，仍需调用更高层逻辑区分预期邻接与额外重叠。
    """
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    for name, value in (
        ("first_face_index", first_face_index),
        ("second_face_index", second_face_index),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise SurfaceGeometryError(f"{name} must be an integer")
        if not 0 <= value < len(surface.triangles):
            raise SurfaceGeometryError(f"{name} is out of range")
    if first_face_index == second_face_index:
        raise SurfaceGeometryError("triangle pair must contain two different faces")
    for name, value, maximum in (
        ("absolute_tolerance_m", absolute_tolerance_m, 1e-3),
        ("relative_tolerance", relative_tolerance, 1e-3),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SurfaceGeometryError(f"{name} must be a finite non-negative number")
        if not math.isfinite(value) or not 0 <= value <= maximum:
            raise SurfaceGeometryError(f"{name} must be a finite non-negative number")

    first = [surface.vertices_m[index] for index in surface.triangles[first_face_index]]
    second = [surface.vertices_m[index] for index in surface.triangles[second_face_index]]
    edges_first = [_sub(first[(i + 1) % 3], first[i]) for i in range(3)]
    edges_second = [_sub(second[(i + 1) % 3], second[i]) for i in range(3)]
    normal_first = _cross(edges_first[0], _sub(first[2], first[0]))
    normal_second = _cross(edges_second[0], _sub(second[2], second[0]))

    # 容差尺度取三角形自身的边长，不把两面之间的距离计入尺度。
    scale = max(_length(edge) for edge in edges_first + edges_second)
    tolerance = float(absolute_tolerance_m) + float(relative_tolerance) * scale
    # 面积量纲为 m²；相对阈值用于拦截近共线、数值条件很差的面。
    # 这不是把近退化面判为无效，而是拒绝对其作肯定几何结论。
    degeneracy_threshold = max(1e-30, scale * scale * 1e-12)
    first_area_twice = _length(normal_first)
    second_area_twice = _length(normal_second)
    if (
        not math.isfinite(scale)
        or scale <= 0.0
        or not math.isfinite(first_area_twice)
        or not math.isfinite(second_area_twice)
        or first_area_twice <= degeneracy_threshold
        or second_area_twice <= degeneracy_threshold
    ):
        return {
            "status": "indeterminate",
            "reason": "degenerate_or_ill_conditioned_triangle",
            "tested_axis_count": 0,
            "tolerance_m": tolerance,
            "degeneracy_threshold_m2": degeneracy_threshold,
        }

    axes = [normal_first, normal_second]
    axes.extend(_cross(edge_a, edge_b) for edge_a in edges_first for edge_b in edges_second)
    # 面内边法线补足共面三角形的二维分离轴。
    axes.extend(_cross(normal_first, edge) for edge in edges_first)
    axes.extend(_cross(normal_second, edge) for edge in edges_second)

    tested_axes = 0
    near_gap_axes = []
    for axis in axes:
        magnitude = _length(axis)
        if not math.isfinite(magnitude):
            return {
                "status": "indeterminate",
                "reason": "non_finite_separating_axis",
                "tested_axis_count": tested_axes,
                "tolerance_m": tolerance,
            }
        if magnitude <= 1e-30:
            continue
        unit_axis = tuple(value / magnitude for value in axis)
        first_projection = [_dot(point, unit_axis) for point in first]
        second_projection = [_dot(point, unit_axis) for point in second]
        first_min, first_max = min(first_projection), max(first_projection)
        second_min, second_max = min(second_projection), max(second_projection)
        gap = max(first_min - second_max, second_min - first_max)
        tested_axes += 1
        if gap > tolerance:
            return {
                "status": "separated",
                "reason": "separating_axis_found",
                "tested_axis_count": tested_axes,
                "separation_lower_bound_m": gap,
                "tolerance_m": tolerance,
            }
        if gap > 0.0:
            near_gap_axes.append(gap)

    if tested_axes == 0:
        status = "indeterminate"
        reason = "no_reliable_separating_axes"
    elif near_gap_axes:
        status = "indeterminate"
        reason = "gap_within_tolerance_band"
    else:
        status = "intersecting"
        reason = "no_separating_axis"

    shared_vertices = sorted(
        set(surface.triangles[first_face_index]).intersection(
            surface.triangles[second_face_index]
        )
    )
    return {
        "status": status,
        "reason": reason,
        "tested_axis_count": tested_axes,
        "tolerance_m": tolerance,
        "shared_vertex_count": len(shared_vertices),
        "shared_vertex_indices": shared_vertices,
        "shared_feature_resolution": (
            "requires_additional_overlap_analysis" if shared_vertices else "not_applicable"
        ),
        "limitations": [
            "intersecting 包含边界接触，不等于存在正面积穿透。",
            "共享顶点或边的面即使相交，也尚未区分预期邻接与公共特征之外的额外重叠。",
            "容差带内的微小间隙返回 indeterminate，不得视为分离或通过。",
            "单对三角形结果不构成整网格无自交证明。",
        ],
    }
