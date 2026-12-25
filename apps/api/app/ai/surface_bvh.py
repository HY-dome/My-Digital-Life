"""Bounding-volume hierarchy acceleration for validated triangle surfaces."""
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
    # The triangle test deliberately accepts tiny barycentric/fraction
    # tolerances. Expand node bounds by the corresponding scale so the BVH
    # broad phase cannot reject a hit that the narrow phase would accept.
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


def _make_bvh(surface: TriangleMeshSurface, root: _BVHNode, leaf_size: int) -> TriangleMeshBVH:
    """Create a BVH only from validated builder/refit paths."""
    bvh = object.__new__(TriangleMeshBVH)
    object.__setattr__(bvh, "surface", surface)
    object.__setattr__(bvh, "root", root)
    object.__setattr__(bvh, "leaf_size", leaf_size)
    return bvh


def build_triangle_mesh_bvh(surface: TriangleMeshSurface, *, leaf_size: int = 8) -> TriangleMeshBVH:
    """Build a deterministic median-split BVH over a validated triangle mesh."""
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
    """Refit node bounds after vertex deformation with unchanged face topology."""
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

    return _make_bvh(updated_surface, refit(bvh.root), bvh.leaf_size)


def closest_point_on_bvh(bvh: TriangleMeshBVH, point_m) -> dict:
    """Nearest point query with branch-and-bound AABB pruning."""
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
    """Return the first segment hit using segment/AABB traversal."""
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
