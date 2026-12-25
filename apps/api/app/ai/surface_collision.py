"""Validated triangle-mesh proximity and segment queries for sandbox geometry.

This module is a geometry substrate, not a complete rigid-body collision
solver. It intentionally has no implicit asset loading or real-device output.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


class SurfaceGeometryError(ValueError):
    """Raised when a triangle surface or query is malformed."""


@dataclass(frozen=True, init=False)
class TriangleMeshSurface:
    vertices_m: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]


def _vec3(value, label: str, *, bound: float = 100000.0) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SurfaceGeometryError(f"{label} must contain exactly three numbers")
    result = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise SurfaceGeometryError(f"{label} must contain finite bounded numbers")
        try:
            number = float(component)
        except OverflowError as exc:
            raise SurfaceGeometryError(f"{label} must contain finite bounded numbers") from exc
        if not math.isfinite(number) or abs(number) > bound:
            raise SurfaceGeometryError(f"{label} must contain finite bounded numbers")
        result.append(number)
    return tuple(result)


def build_triangle_mesh_surface(vertices_m, triangles) -> TriangleMeshSurface:
    """Validate and freeze a meter-space indexed triangle surface."""
    if not isinstance(vertices_m, (list, tuple)) or not 3 <= len(vertices_m) <= 200000:
        raise SurfaceGeometryError("vertices_m must contain 3 to 200000 vertices")
    if not isinstance(triangles, (list, tuple)) or not 1 <= len(triangles) <= 400000:
        raise SurfaceGeometryError("triangles must contain 1 to 400000 faces")
    vertices = tuple(_vec3(vertex, f"vertices_m[{index}]") for index, vertex in enumerate(vertices_m))
    faces = []
    for face_index, face in enumerate(triangles):
        if not isinstance(face, (list, tuple)) or len(face) != 3:
            raise SurfaceGeometryError(f"triangles[{face_index}] must contain three indices")
        if any(isinstance(index, bool) or not isinstance(index, int) for index in face):
            raise SurfaceGeometryError(f"triangles[{face_index}] indices must be integers")
        a, b, c = face
        if any(index < 0 or index >= len(vertices) for index in (a, b, c)):
            raise SurfaceGeometryError(f"triangles[{face_index}] contains an out-of-range index")
        if len({a, b, c}) != 3:
            raise SurfaceGeometryError(f"triangles[{face_index}] repeats a vertex index")
        ab = tuple(vertices[b][axis] - vertices[a][axis] for axis in range(3))
        ac = tuple(vertices[c][axis] - vertices[a][axis] for axis in range(3))
        cross = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        if sum(value * value for value in cross) <= 1e-24:
            raise SurfaceGeometryError(f"triangles[{face_index}] is degenerate")
        faces.append((a, b, c))
    # Keep construction behind this validator so callers cannot create an
    # unchecked surface by invoking the dataclass constructor directly.
    surface = object.__new__(TriangleMeshSurface)
    object.__setattr__(surface, "vertices_m", vertices)
    object.__setattr__(surface, "triangles", tuple(faces))
    return surface


def _closest_point_triangle(point, a, b, c):
    """Return closest point and barycentric coordinates (Ericson region tests)."""
    ab = tuple(b[i] - a[i] for i in range(3))
    ac = tuple(c[i] - a[i] for i in range(3))
    ap = tuple(point[i] - a[i] for i in range(3))
    dot_ab_ap = sum(ab[i] * ap[i] for i in range(3))
    dot_ac_ap = sum(ac[i] * ap[i] for i in range(3))
    if dot_ab_ap <= 0.0 and dot_ac_ap <= 0.0:
        return a, (1.0, 0.0, 0.0)

    bp = tuple(point[i] - b[i] for i in range(3))
    dot_ab_bp = sum(ab[i] * bp[i] for i in range(3))
    dot_ac_bp = sum(ac[i] * bp[i] for i in range(3))
    if dot_ab_bp >= 0.0 and dot_ac_bp <= dot_ab_bp:
        return b, (0.0, 1.0, 0.0)

    vc = dot_ab_ap * dot_ac_bp - dot_ab_bp * dot_ac_ap
    if vc <= 0.0 and dot_ab_ap >= 0.0 and dot_ab_bp <= 0.0:
        v = dot_ab_ap / (dot_ab_ap - dot_ab_bp)
        return tuple(a[i] + v * ab[i] for i in range(3)), (1.0 - v, v, 0.0)

    cp = tuple(point[i] - c[i] for i in range(3))
    dot_ab_cp = sum(ab[i] * cp[i] for i in range(3))
    dot_ac_cp = sum(ac[i] * cp[i] for i in range(3))
    if dot_ac_cp >= 0.0 and dot_ab_cp <= dot_ac_cp:
        return c, (0.0, 0.0, 1.0)

    vb = dot_ab_cp * dot_ac_ap - dot_ab_ap * dot_ac_cp
    if vb <= 0.0 and dot_ac_ap >= 0.0 and dot_ac_cp <= 0.0:
        w = dot_ac_ap / (dot_ac_ap - dot_ac_cp)
        return tuple(a[i] + w * ac[i] for i in range(3)), (1.0 - w, 0.0, w)

    va = dot_ab_bp * dot_ac_cp - dot_ab_cp * dot_ac_bp
    if va <= 0.0 and (dot_ac_bp - dot_ab_bp) >= 0.0 and (dot_ab_cp - dot_ac_cp) >= 0.0:
        w = (dot_ac_bp - dot_ab_bp) / (
            (dot_ac_bp - dot_ab_bp) + (dot_ab_cp - dot_ac_cp)
        )
        return tuple(b[i] + w * (c[i] - b[i]) for i in range(3)), (0.0, 1.0 - w, w)

    denominator = 1.0 / (va + vb + vc)
    v = vb * denominator
    w = vc * denominator
    return (
        tuple(a[i] + ab[i] * v + ac[i] * w for i in range(3)),
        (1.0 - v - w, v, w),
    )


def _aabb_distance_squared(point, a, b, c):
    total = 0.0
    for axis in range(3):
        low = min(a[axis], b[axis], c[axis])
        high = max(a[axis], b[axis], c[axis])
        delta = low - point[axis] if point[axis] < low else point[axis] - high if point[axis] > high else 0.0
        total += delta * delta
    return total


def closest_point_on_surface(surface: TriangleMeshSurface, point_m) -> dict:
    """Find the nearest point on the mesh; deterministic O(face-count) query."""
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    point = _vec3(point_m, "point_m")
    best = None
    best_distance_squared = math.inf
    for face_index, face in enumerate(surface.triangles):
        a, b, c = (surface.vertices_m[index] for index in face)
        if _aabb_distance_squared(point, a, b, c) > best_distance_squared:
            continue
        closest, barycentric = _closest_point_triangle(point, a, b, c)
        distance_squared = sum((point[i] - closest[i]) ** 2 for i in range(3))
        if distance_squared < best_distance_squared:
            ab = tuple(b[i] - a[i] for i in range(3))
            ac = tuple(c[i] - a[i] for i in range(3))
            normal = (
                ab[1] * ac[2] - ab[2] * ac[1],
                ab[2] * ac[0] - ab[0] * ac[2],
                ab[0] * ac[1] - ab[1] * ac[0],
            )
            norm = math.sqrt(sum(value * value for value in normal))
            best_distance_squared = distance_squared
            best = {
                "face_index": face_index,
                "point_m": list(closest),
                "distance_m": math.sqrt(distance_squared),
                "barycentric": list(barycentric),
                "normal_xyz": [value / norm for value in normal],
            }
    return best


def _segment_triangle_hit(start, end, a, b, c):
    """Moller-Trumbore segment hit, returning fraction and barycentric weights."""
    direction = tuple(end[i] - start[i] for i in range(3))
    edge1 = tuple(b[i] - a[i] for i in range(3))
    edge2 = tuple(c[i] - a[i] for i in range(3))
    pvec = (
        direction[1] * edge2[2] - direction[2] * edge2[1],
        direction[2] * edge2[0] - direction[0] * edge2[2],
        direction[0] * edge2[1] - direction[1] * edge2[0],
    )
    determinant = sum(edge1[i] * pvec[i] for i in range(3))
    if abs(determinant) <= 1e-12:
        return None
    inverse = 1.0 / determinant
    tvec = tuple(start[i] - a[i] for i in range(3))
    u = sum(tvec[i] * pvec[i] for i in range(3)) * inverse
    if u < -1e-10 or u > 1.0 + 1e-10:
        return None
    qvec = (
        tvec[1] * edge1[2] - tvec[2] * edge1[1],
        tvec[2] * edge1[0] - tvec[0] * edge1[2],
        tvec[0] * edge1[1] - tvec[1] * edge1[0],
    )
    v = sum(direction[i] * qvec[i] for i in range(3)) * inverse
    if v < -1e-10 or u + v > 1.0 + 1e-10:
        return None
    fraction = sum(edge2[i] * qvec[i] for i in range(3)) * inverse
    if fraction < -1e-10 or fraction > 1.0 + 1e-10:
        return None
    fraction = min(1.0, max(0.0, fraction))
    return fraction, (1.0 - u - v, u, v)


def segment_surface_intersection(surface: TriangleMeshSurface, start_m, end_m) -> dict | None:
    """Return the first segment/triangle hit, or None when there is no hit."""
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    start = _vec3(start_m, "start_m")
    end = _vec3(end_m, "end_m")
    if sum((end[i] - start[i]) ** 2 for i in range(3)) <= 1e-24:
        raise SurfaceGeometryError("segment endpoints must be different")
    best = None
    for face_index, face in enumerate(surface.triangles):
        a, b, c = (surface.vertices_m[index] for index in face)
        hit = _segment_triangle_hit(start, end, a, b, c)
        if hit is not None and (best is None or hit[0] < best["fraction"]):
            fraction, barycentric = hit
            point = [start[i] + fraction * (end[i] - start[i]) for i in range(3)]
            best = {
                "face_index": face_index,
                "fraction": fraction,
                "point_m": point,
                "barycentric": list(barycentric),
            }
    return best
