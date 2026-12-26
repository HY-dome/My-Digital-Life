"""用于经过校验的三角表面的包围体层次结构（BVH）加速。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from app.ai.surface_collision import (
    SurfaceGeometryError,
    TriangleMeshSurface,
    _closest_point_triangle,
    _segment_triangle_hit,
    _vec3,
)


@dataclass(frozen=True)
class _BVHNode:
    minimum: tuple[float, float, float]
    maximum: tuple[float, float, float]
    face_indices: tuple[int, ...] = ()
    left: "_BVHNode | None" = None
    right: "_BVHNode | None" = None


def _face_bounds(surface: TriangleMeshSurface, face_index: int):
    face = surface.triangles[face_index]
    points = [surface.vertices_m[index] for index in face]
    minimum = tuple(min(point[axis] for point in points) for axis in range(3))
    maximum = tuple(max(point[axis] for point in points) for axis in range(3))
    centroid = tuple(sum(point[axis] for point in points) / 3.0 for axis in range(3))
    return minimum, maximum, centroid


def _union_bounds(bounds):
    return (
        tuple(min(item[0][axis] for item in bounds) for axis in range(3)),
        tuple(max(item[1][axis] for item in bounds) for axis in range(3)),
    )


def _point_aabb_distance_squared(point, minimum, maximum):
    distance = 0.0
    for axis in range(3):
        delta = minimum[axis] - point[axis] if point[axis] < minimum[axis] else (
            point[axis] - maximum[axis] if point[axis] > maximum[axis] else 0.0
        )
        distance += delta * delta
    return distance


def _segment_aabb_entry(start, end, minimum, maximum):
    direction = tuple(end[axis] - start[axis] for axis in range(3))
    # 三角形精确测试有意接受极小的重心坐标/线段比例容差。
    # 因此需要按对应尺度扩展节点边界，避免 BVH 宽相位
    # 错误排除本应由窄相位接受的命中。
    scale = max(
        math.sqrt(sum(component * component for component in direction)),
        *(maximum[axis] - minimum[axis] for axis in range(3)),
    )
    padding = 1e-10 * scale
    t_min, t_max = 0.0, 1.0
    for axis in range(3):
        lower = minimum[axis] - padding
        upper = maximum[axis] + padding
        if direction[axis] == 0.0:
            if start[axis] < lower or start[axis] > upper:
                return None
            continue
        inverse = 1.0 / direction[axis]
        near = (lower - start[axis]) * inverse
        far = (upper - start[axis]) * inverse
        if near > far:
            near, far = far, near
        t_min = max(t_min, near)
        t_max = min(t_max, far)
        if t_min > t_max:
            return None
    return t_min


@dataclass(frozen=True, init=False)
class TriangleMeshBVH:
    surface: TriangleMeshSurface
    root: _BVHNode
    leaf_size: int
    baseline_quality: float


def _aabb_surface_area(minimum, maximum) -> float:
    x = max(0.0, maximum[0] - minimum[0])
    y = max(0.0, maximum[1] - minimum[1])
    z = max(0.0, maximum[2] - minimum[2])
    return 2.0 * (x * y + y * z + z * x)


def _hierarchy_cost(node: _BVHNode) -> float:
    """类似 SAH 的遍历成本：内部节点表面积，加上按面数加权的叶节点表面积。"""
    area = _aabb_surface_area(node.minimum, node.maximum)
    if node.face_indices:
        return area * len(node.face_indices)
    if node.left is None or node.right is None:
        raise SurfaceGeometryError("BVH internal node is malformed")
    return area + _hierarchy_cost(node.left) + _hierarchy_cost(node.right)


def _normalized_hierarchy_quality(root: _BVHNode) -> float:
    root_area = _aabb_surface_area(root.minimum, root.maximum)
    if not math.isfinite(root_area) or root_area <= 0.0:
        raise SurfaceGeometryError("BVH root bounds must have positive finite surface area")
    cost = _hierarchy_cost(root)
    quality = cost / root_area
    if not math.isfinite(quality) or quality <= 0.0:
        raise SurfaceGeometryError("BVH hierarchy quality must be positive and finite")
    return quality


def _make_bvh(
    surface: TriangleMeshSurface,
    root: _BVHNode,
    leaf_size: int,
    *,
    baseline_quality: float | None = None,
) -> TriangleMeshBVH:
    """BVH 只能通过经过校验的构建或重拟合流程创建。"""
    bvh = object.__new__(TriangleMeshBVH)
    object.__setattr__(bvh, "surface", surface)
    object.__setattr__(bvh, "root", root)
    object.__setattr__(bvh, "leaf_size", leaf_size)
    quality = _normalized_hierarchy_quality(root)
    object.__setattr__(
        bvh,
        "baseline_quality",
        quality if baseline_quality is None else baseline_quality,
    )
    return bvh


def build_triangle_mesh_bvh(surface: TriangleMeshSurface, *, leaf_size: int = 8) -> TriangleMeshBVH:
    """为经过校验的三角网格构建确定性的中位数分割 BVH。"""
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    if isinstance(leaf_size, bool) or not isinstance(leaf_size, int) or not 1 <= leaf_size <= 128:
        raise SurfaceGeometryError("leaf_size must be an integer from 1 to 128")
    face_data = [_face_bounds(surface, index) for index in range(len(surface.triangles))]

    def build(indices):
        bounds = [face_data[index] for index in indices]
        minimum, maximum = _union_bounds(bounds)
        if len(indices) <= leaf_size:
            return _BVHNode(minimum, maximum, tuple(sorted(indices)))
        extents = [maximum[axis] - minimum[axis] for axis in range(3)]
        split_axis = max(range(3), key=lambda axis: (extents[axis], -axis))
        ordered = sorted(indices, key=lambda index: (face_data[index][2][split_axis], index))
        middle = len(ordered) // 2
        left = build(ordered[:middle])
        right = build(ordered[middle:])
        return _BVHNode(minimum, maximum, (), left, right)

    return _make_bvh(surface, build(list(range(len(surface.triangles)))), leaf_size)




def refit_triangle_mesh_bvh(bvh: TriangleMeshBVH, updated_surface: TriangleMeshSurface) -> TriangleMeshBVH:
    """在面拓扑不变的前提下，顶点形变后重新拟合节点边界。"""
    if not isinstance(bvh, TriangleMeshBVH):
        raise SurfaceGeometryError("bvh must be a TriangleMeshBVH")
    if not isinstance(updated_surface, TriangleMeshSurface):
        raise SurfaceGeometryError("updated_surface must be a validated TriangleMeshSurface")
    if updated_surface.triangles != bvh.surface.triangles:
        raise SurfaceGeometryError("updated surface topology must exactly match the BVH source topology")

    def refit(node: _BVHNode) -> _BVHNode:
        if node.face_indices:
            bounds = [_face_bounds(updated_surface, index) for index in node.face_indices]
            minimum, maximum = _union_bounds(bounds)
            return _BVHNode(minimum, maximum, node.face_indices)
        if node.left is None or node.right is None:
            raise SurfaceGeometryError("BVH internal node is malformed")
        left = refit(node.left)
        right = refit(node.right)
        minimum = tuple(min(left.minimum[axis], right.minimum[axis]) for axis in range(3))
        maximum = tuple(max(left.maximum[axis], right.maximum[axis]) for axis in range(3))
        return _BVHNode(minimum, maximum, (), left, right)

    return _make_bvh(
        updated_surface,
        refit(bvh.root),
        bvh.leaf_size,
        baseline_quality=bvh.baseline_quality,
    )


def measure_bvh_quality(bvh: TriangleMeshBVH) -> dict:
    """Return an SAH-like quality estimate relative to the original build.

    A ratio near 1 means the refitted hierarchy has similar normalized bounds
    cost to its build-time baseline. This is a rebuild heuristic, not a runtime
    performance measurement.
    """
    if not isinstance(bvh, TriangleMeshBVH):
        raise SurfaceGeometryError("bvh must be a TriangleMeshBVH")
    current = _normalized_hierarchy_quality(bvh.root)
    baseline = bvh.baseline_quality
    ratio = current / baseline
    if not math.isfinite(ratio) or ratio <= 0.0:
        raise SurfaceGeometryError("BVH quality ratio must be positive and finite")
    return {
        "baseline_quality": baseline,
        "current_quality": current,
        "quality_ratio": ratio,
    }


def should_rebuild_bvh(
    bvh: TriangleMeshBVH,
    *,
    max_quality_ratio: float = 2.0,
) -> bool:
    """当重拟合后的归一化层级成本明显恶化时，建议完整重建 BVH。"""
    if isinstance(max_quality_ratio, bool) or not isinstance(max_quality_ratio, (int, float)):
        raise SurfaceGeometryError("max_quality_ratio must be a finite number greater than 1")
    try:
        threshold = float(max_quality_ratio)
    except (OverflowError, ValueError):
        raise SurfaceGeometryError(
            "max_quality_ratio must be a finite number greater than 1"
        ) from None
    if not math.isfinite(threshold) or threshold <= 1.0:
        raise SurfaceGeometryError("max_quality_ratio must be a finite number greater than 1")
    return measure_bvh_quality(bvh)["quality_ratio"] >= threshold


def closest_point_on_bvh(bvh: TriangleMeshBVH, point_m) -> dict:
    """使用分支定界和 AABB 剪枝执行最近点查询。"""
    if not isinstance(bvh, TriangleMeshBVH):
        raise SurfaceGeometryError("bvh must be a TriangleMeshBVH")
    point = _vec3(point_m, "point_m")
    best = None
    best_squared = math.inf
    stack = [bvh.root]
    while stack:
        node = stack.pop()
        if _point_aabb_distance_squared(point, node.minimum, node.maximum) > best_squared:
            continue
        if node.face_indices:
            for face_index in node.face_indices:
                face = bvh.surface.triangles[face_index]
                a, b, c = (bvh.surface.vertices_m[index] for index in face)
                closest, barycentric = _closest_point_triangle(point, a, b, c)
                distance_squared = sum((point[axis] - closest[axis]) ** 2 for axis in range(3))
                if distance_squared < best_squared or (
                    distance_squared == best_squared
                    and (best is None or face_index < best["face_index"])
                ):
                    ab = tuple(b[axis] - a[axis] for axis in range(3))
                    ac = tuple(c[axis] - a[axis] for axis in range(3))
                    normal = (
                        ab[1] * ac[2] - ab[2] * ac[1],
                        ab[2] * ac[0] - ab[0] * ac[2],
                        ab[0] * ac[1] - ab[1] * ac[0],
                    )
                    norm = math.sqrt(sum(component * component for component in normal))
                    best_squared = distance_squared
                    best = {
                        "face_index": face_index,
                        "point_m": list(closest),
                        "distance_m": math.sqrt(distance_squared),
                        "barycentric": list(barycentric),
                        "normal_xyz": [component / norm for component in normal],
                    }
        else:
            children = [child for child in (node.left, node.right) if child is not None]
            children.sort(
                key=lambda child: _point_aabb_distance_squared(point, child.minimum, child.maximum),
                reverse=True,
            )
            stack.extend(children)
    return best


def segment_bvh_intersection(bvh: TriangleMeshBVH, start_m, end_m) -> dict | None:
    """通过线段/AABB 遍历返回最先命中的交点。"""
    if not isinstance(bvh, TriangleMeshBVH):
        raise SurfaceGeometryError("bvh must be a TriangleMeshBVH")
    start = _vec3(start_m, "start_m")
    end = _vec3(end_m, "end_m")
    if sum((end[axis] - start[axis]) ** 2 for axis in range(3)) <= 1e-24:
        raise SurfaceGeometryError("segment endpoints must be different")
    best = None
    stack = [bvh.root]
    while stack:
        node = stack.pop()
        entry = _segment_aabb_entry(start, end, node.minimum, node.maximum)
        if entry is None or (best is not None and entry > best["fraction"]):
            continue
        if node.face_indices:
            for face_index in node.face_indices:
                face = bvh.surface.triangles[face_index]
                a, b, c = (bvh.surface.vertices_m[index] for index in face)
                hit = _segment_triangle_hit(start, end, a, b, c)
                if hit is not None and (
                    best is None
                    or hit[0] < best["fraction"]
                    or (hit[0] == best["fraction"] and face_index < best["face_index"])
                ):
                    fraction, barycentric = hit
                    best = {
                        "face_index": face_index,
                        "fraction": fraction,
                        "point_m": [start[axis] + fraction * (end[axis] - start[axis]) for axis in range(3)],
                        "barycentric": list(barycentric),
                    }
        else:
            children = []
            for child in (node.left, node.right):
                if child is not None:
                    child_entry = _segment_aabb_entry(start, end, child.minimum, child.maximum)
                    if child_entry is not None and (best is None or child_entry <= best["fraction"]):
                        children.append((child_entry, child))
            children.sort(key=lambda item: item[0], reverse=True)
            stack.extend(child for _, child in children)
    return best
