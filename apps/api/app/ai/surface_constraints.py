"""Explicit one-sided soft-surface clearance constraints against a bone mesh.

This sandbox primitive requires caller-supplied outward directions. It does
not infer inside/outside from triangle winding or solve contact dynamics.
"""
from __future__ import annotations

import math

from app.ai.surface_bvh import TriangleMeshBVH, closest_point_on_bvh
from app.ai.surface_collision import (
    SurfaceGeometryError,
    TriangleMeshSurface,
    _vec3,
    build_triangle_mesh_surface,
)


class SurfaceConstraintError(ValueError):
    """Raised when surface-clearance constraint inputs are invalid."""


def _unit_direction(value, label: str) -> tuple[float, float, float]:
    try:
        vector = _vec3(value, label, bound=1e6)
    except SurfaceGeometryError as exc:
        raise SurfaceConstraintError(str(exc)) from exc
    length = math.sqrt(sum(component * component for component in vector))
    if not math.isfinite(length) or length < 1e-8:
        raise SurfaceConstraintError(f"{label} must be a non-zero finite direction")
    return tuple(component / length for component in vector)


def constrain_surface_clearance(
    surface: TriangleMeshSurface,
    bone_bvh: TriangleMeshBVH,
    outward_directions,
    *,
    minimum_clearance_m: float = 0.005,
) -> tuple[TriangleMeshSurface, dict]:
    """Push surface vertices outward to maintain a one-sided bone clearance.

    outward_directions supplies one anatomical outward direction per surface
    vertex, expressed in the same model frame as both meshes. For each vertex,
    the signed gap is dot(vertex - closest_bone_point, outward_direction).
    Vertices below the requested clearance are translated along that direction.

    The result is a geometric position correction only; it does not compute
    forces, preserve volume, distribute corrections through a soft-body mesh,
    or establish whether a point is anatomically inside/outside the bone.
    """
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceConstraintError("surface must be a validated TriangleMeshSurface")
    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise SurfaceConstraintError("bone_bvh must be a validated TriangleMeshBVH")
    if not isinstance(outward_directions, (list, tuple)) or len(outward_directions) != len(surface.vertices_m):
        raise SurfaceConstraintError("outward_directions must contain one direction per surface vertex")
    if isinstance(minimum_clearance_m, bool) or not isinstance(minimum_clearance_m, (int, float)):
        raise SurfaceConstraintError("minimum_clearance_m must be finite and between 0 and 1 meter")
    try:
        clearance = float(minimum_clearance_m)
    except (OverflowError, ValueError):
        raise SurfaceConstraintError(
            "minimum_clearance_m must be finite and between 0 and 1 meter"
        ) from None
    if not math.isfinite(clearance) or not 0.0 <= clearance <= 1.0:
        raise SurfaceConstraintError("minimum_clearance_m must be finite and between 0 and 1 meter")

    corrected_vertices = []
    corrections = []
    maximum_correction = 0.0
    for index, (vertex, direction_input) in enumerate(zip(surface.vertices_m, outward_directions)):
        direction = _unit_direction(direction_input, f"outward_directions[{index}]")
        nearest = closest_point_on_bvh(bone_bvh, vertex)
        if nearest is None:
            raise SurfaceConstraintError("bone BVH contains no queryable surface")
        separation = tuple(vertex[axis] - nearest["point_m"][axis] for axis in range(3))
        signed_gap = sum(separation[axis] * direction[axis] for axis in range(3))
        correction = max(0.0, clearance - signed_gap)
        corrected = tuple(vertex[axis] + correction * direction[axis] for axis in range(3))
        corrected_vertices.append(corrected)
        corrections.append({
            "vertex_index": index,
            "bone_face_index": nearest["face_index"],
            "signed_gap_before_m": signed_gap,
            "correction_m": correction,
            "signed_gap_after_m": signed_gap + correction,
        })
        maximum_correction = max(maximum_correction, correction)

    try:
        constrained = build_triangle_mesh_surface(
            corrected_vertices,
            [list(face) for face in surface.triangles],
        )
    except SurfaceGeometryError as exc:
        raise SurfaceConstraintError(f"clearance correction produced invalid surface geometry: {exc}") from exc

    corrected_count = sum(item["correction_m"] > 0.0 for item in corrections)
    return constrained, {
        "vertex_count": len(corrected_vertices),
        "corrected_vertex_count": corrected_count,
        "maximum_correction_m": maximum_correction,
        "minimum_clearance_m": clearance,
        "vertex_corrections": corrections,
    }
