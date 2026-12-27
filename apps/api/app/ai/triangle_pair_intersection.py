"""稳健三角形对分离轴筛查。

该模块判断两个非退化三角形的几何集合是否分离或接触。
容差带内的微小间隙返回 indeterminate；共享边与共享单顶点在局部楔形可解析时区分预期接触和额外交叉，
重复面明确报告额外重叠。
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


def _resolve_shared_feature(first, second, shared_indices, tolerance, shared_points):
    """解析共享边/顶点的局部接触；数值不稳定时保守返回不确定。"""
    count = len(shared_indices)
    if count == 0:
        return {"status": "not_applicable", "extra_overlap": None}
    if count == 1:
        shared = shared_points[0]
        first_third = [point for point in first if _length(_sub(point, shared)) > tolerance]
        second_third = [point for point in second if _length(_sub(point, shared)) > tolerance]
        if len(first_third) != 2 or len(second_third) != 2:
            return {
                "status": "indeterminate_shared_vertex",
                "extra_overlap": None,
                "reason": "shared_vertex_wedge_not_resolved",
            }
        first_edges = [_sub(point, shared) for point in first_third]
        second_edges = [_sub(point, shared) for point in second_third]
        first_normal = _cross(first_edges[0], first_edges[1])
        second_normal = _cross(second_edges[0], second_edges[1])
        first_normal_length = _length(first_normal)
        second_normal_length = _length(second_normal)
        if min(first_normal_length, second_normal_length) <= max(1e-30, tolerance * tolerance):
            return {
                "status": "indeterminate_shared_vertex",
                "extra_overlap": None,
                "reason": "shared_vertex_triangle_is_ill_conditioned",
            }

        def ray_in_wedge(direction, edges):
            aa = _dot(edges[0], edges[0])
            ab = _dot(edges[0], edges[1])
            bb = _dot(edges[1], edges[1])
            determinant = aa * bb - ab * ab
            if determinant <= max(1e-30, aa * bb * 1e-12):
                return None
            da = _dot(direction, edges[0])
            db = _dot(direction, edges[1])
            alpha = (da * bb - db * ab) / determinant
            beta = (db * aa - da * ab) / determinant
            reconstructed = tuple(alpha * edges[0][axis] + beta * edges[1][axis] for axis in range(3))
            residual = _length(_sub(direction, reconstructed))
            direction_length = _length(direction)
            coefficient_tolerance = max(1e-10, tolerance / max(direction_length, tolerance))
            if residual > max(tolerance, direction_length * 1e-9):
                return False
            return alpha >= -coefficient_tolerance and beta >= -coefficient_tolerance

        plane_cross = _cross(first_normal, second_normal)
        plane_cross_length = _length(plane_cross)
        angular_sine = plane_cross_length / (first_normal_length * second_normal_length)
        if angular_sine > 1e-8:
            direction = tuple(value / plane_cross_length for value in plane_cross)
            for ray in (direction, tuple(-value for value in direction)):
                first_contains = ray_in_wedge(ray, first_edges)
                second_contains = ray_in_wedge(ray, second_edges)
                if first_contains is None or second_contains is None:
                    break
                if first_contains and second_contains:
                    return {
                        "status": "shared_vertex_extra_overlap",
                        "extra_overlap": True,
                        "reason": "non_coplanar_triangle_wedges_share_intersection_ray",
                    }
            else:
                return {
                    "status": "resolved_shared_vertex_only",
                    "extra_overlap": False,
                    "reason": "non_coplanar_triangle_wedges_meet_only_at_shared_vertex",
                }

        first_unit = tuple(value / first_normal_length for value in first_normal)
        plane_gaps = [
            abs(_dot(_sub(point, shared), first_unit))
            for point in second_third
        ]
        if max(plane_gaps) > tolerance:
            return {
                "status": "indeterminate_shared_vertex",
                "extra_overlap": None,
                "reason": "near_coplanar_shared_vertex_planes_not_coincident",
            }
        # 共面时，任一三角形的边射线落入另一个三角形在公共点处的
        # 局部扇形，即表示公共点之外仍有线段或面积重叠。
        for direction in first_edges:
            inside = ray_in_wedge(direction, second_edges)
            if inside is None:
                break
            if inside:
                return {
                    "status": "shared_vertex_extra_overlap",
                    "extra_overlap": True,
                    "reason": "coplanar_triangle_wedges_overlap_beyond_shared_vertex",
                }
        else:
            for direction in second_edges:
                inside = ray_in_wedge(direction, first_edges)
                if inside is None:
                    break
                if inside:
                    return {
                        "status": "shared_vertex_extra_overlap",
                        "extra_overlap": True,
                        "reason": "coplanar_triangle_wedges_overlap_beyond_shared_vertex",
                    }
            else:
                return {
                    "status": "resolved_shared_vertex_only",
                    "extra_overlap": False,
                    "reason": "coplanar_triangle_wedges_are_disjoint_beyond_shared_vertex",
                }
        return {
            "status": "indeterminate_shared_vertex",
            "extra_overlap": None,
            "reason": "shared_vertex_wedge_numerics_unresolved",
        }
    if count == 3:
        return {
            "status": "duplicate_face_overlap",
            "extra_overlap": True,
            "reason": "duplicate_or_reversed_triangle_face",
        }

    # 两面共享一条拓扑边。不同平面沿该公共边相交时，交集只能是
    # 两个三角形各自落在公共边上的部分；近共面情形则需比较第三点侧向。
    # 直接使用拓扑共享顶点的坐标，不把空间位置偶然重合的非邻接顶点
    # 错当作公共边端点。
    common_points = list(shared_points)
    if len(common_points) != 2:
        return {
            "status": "indeterminate_shared_edge_identity",
            "extra_overlap": None,
            "reason": "shared_edge_coordinates_not_resolved",
        }
    p, q = common_points
    first_third = next((v for v in first if all(_length(_sub(v, x)) > tolerance for x in common_points)), None)
    second_third = next((v for v in second if all(_length(_sub(v, x)) > tolerance for x in common_points)), None)
    if first_third is None or second_third is None:
        return {
            "status": "indeterminate_shared_edge_identity",
            "extra_overlap": None,
            "reason": "shared_edge_third_vertex_not_resolved",
        }
    edge_vector = _sub(q, p)
    first_normal = _cross(edge_vector, _sub(first_third, p))
    second_normal = _cross(edge_vector, _sub(second_third, p))
    first_length = _length(first_normal)
    second_length = _length(second_normal)
    if min(first_length, second_length) <= max(1e-30, tolerance * tolerance):
        return {
            "status": "indeterminate_shared_edge_degenerate",
            "extra_overlap": None,
            "reason": "shared_edge_triangle_is_ill_conditioned",
        }
    sine = _length(_cross(first_normal, second_normal)) / (first_length * second_length)
    angular_tolerance = 1e-8
    if sine > angular_tolerance:
        return {
            "status": "resolved_shared_edge_only",
            "extra_overlap": False,
            "reason": "distinct_triangle_planes_intersect_along_shared_edge",
        }

    # 近共面时，不用夹角小这一事实推断共面；先验证第三点到对方平面的距离。
    first_unit = tuple(value / first_length for value in first_normal)
    second_unit = tuple(value / second_length for value in second_normal)
    first_plane_gap = abs(_dot(_sub(second_third, p), first_unit))
    second_plane_gap = abs(_dot(_sub(first_third, p), second_unit))
    if max(first_plane_gap, second_plane_gap) > tolerance:
        return {
            "status": "indeterminate_near_coplanar_shared_edge",
            "extra_overlap": None,
            "reason": "near_parallel_planes_not_coplanar_within_tolerance",
        }
    side_first = _dot(_cross(edge_vector, _sub(first_third, p)), first_unit)
    side_second = _dot(_cross(edge_vector, _sub(second_third, p)), first_unit)
    side_threshold = tolerance * _length(edge_vector)
    if abs(side_first) <= side_threshold or abs(side_second) <= side_threshold:
        return {
            "status": "indeterminate_shared_edge_side",
            "extra_overlap": None,
            "reason": "third_vertex_too_close_to_shared_edge",
        }
    same_side = side_first * side_second > 0.0
    return {
        "status": "shared_edge_extra_overlap" if same_side else "resolved_shared_edge_only",
        "extra_overlap": same_side,
        "reason": "coplanar_third_vertices_on_same_side" if same_side else "coplanar_third_vertices_on_opposite_sides",
    }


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
    degeneracy_threshold = max(1e-30, scale * scale * 1e-6)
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
    shared_points = [surface.vertices_m[index] for index in shared_vertices]
    shared_resolution = _resolve_shared_feature(
        first, second, shared_vertices, tolerance, shared_points
    )
    if shared_resolution["status"].startswith("indeterminate"):
        status = "indeterminate"
        reason = shared_resolution["reason"]
    elif shared_resolution.get("extra_overlap") is True:
        status = "intersecting"
        reason = shared_resolution["reason"]
    return {
        "status": status,
        "reason": reason,
        "tested_axis_count": tested_axes,
        "tolerance_m": tolerance,
        "shared_vertex_count": len(shared_vertices),
        "shared_vertex_indices": shared_vertices,
        "shared_feature_resolution": shared_resolution["status"],
        "shared_feature_extra_overlap": shared_resolution.get("extra_overlap"),
        "limitations": [
            "intersecting 包含边界接触，不等于存在正面积穿透。",
            "共享边和共享顶点仅在局部几何关系可可靠解析时确认接触；重复面报告额外交叠，数值不稳定情形保持不确定。",
            "容差带内的微小间隙返回 indeterminate，不得视为分离或通过。",
            "单对三角形结果不构成整网格无自交证明。",
        ],
    }
