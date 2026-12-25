"""Explicit linear-blend skinning for sandbox triangle surfaces.

Inputs must share one meter-space model coordinate frame. This module does
not infer weights, bind poses, joint correspondence, or anatomical validity.
"""
from __future__ import annotations

import math

from app.ai.surface_collision import (
    SurfaceGeometryError,
    TriangleMeshSurface,
    build_triangle_mesh_surface,
    _vec3,
)


class SurfaceSkinningError(ValueError):
    """Raised when skinning inputs or transforms are inconsistent."""


def _quaternion(value, label: str) -> tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise SurfaceSkinningError(f"{label} must contain four finite values")
    values = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise SurfaceSkinningError(f"{label} must contain four finite values")
        try:
            number = float(component)
        except OverflowError as exc:
            raise SurfaceSkinningError(f"{label} must contain four finite values") from exc
        if not math.isfinite(number) or abs(number) > 1e6:
            raise SurfaceSkinningError(f"{label} must contain four finite values")
        values.append(number)
    norm = math.sqrt(sum(value * value for value in values))
    if norm < 1e-8:
        raise SurfaceSkinningError(f"{label} cannot be a zero quaternion")
    return tuple(value / norm for value in values)


def _rotate(q, vector):
    x, y, z, w = q
    uxv = (
        y * vector[2] - z * vector[1],
        z * vector[0] - x * vector[2],
        x * vector[1] - y * vector[0],
    )
    uuxv = (
        y * uxv[2] - z * uxv[1],
        z * uxv[0] - x * uxv[2],
        x * uxv[1] - y * uxv[0],
    )
    return tuple(vector[i] + 2.0 * (w * uxv[i] + uuxv[i]) for i in range(3))


def _transform_map(transforms, label):
    if not isinstance(transforms, list) or not transforms:
        raise SurfaceSkinningError(f"{label} must be a non-empty transform list")
    result = {}
    for index, item in enumerate(transforms):
        if not isinstance(item, dict):
            raise SurfaceSkinningError(f"{label}[{index}] must be an object")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip() or name in result:
            raise SurfaceSkinningError(f"{label} joint names must be unique non-empty strings")
        position = _vec3(item.get("global_position_m"), f"{label}.{name}.global_position_m")
        rotation = _quaternion(item.get("global_rotation_xyzw"), f"{label}.{name}.global_rotation_xyzw")
        scale = item.get("global_scale")
        if isinstance(scale, bool) or not isinstance(scale, (int, float)):
            raise SurfaceSkinningError(f"{label}.{name}.global_scale must be positive and finite")
        try:
            scale = float(scale)
        except OverflowError as exc:
            raise SurfaceSkinningError(f"{label}.{name}.global_scale must be positive and finite") from exc
        if not math.isfinite(scale) or not 1e-6 <= scale <= 1e6:
            raise SurfaceSkinningError(f"{label}.{name}.global_scale must be positive and finite")
        result[name] = (position, rotation, scale)
    return result


def skin_surface_linear_blend(
    bind_surface: TriangleMeshSurface,
    vertex_influences: list[list[dict]],
    bind_global_transforms: list[dict],
    current_global_transforms: list[dict],
) -> TriangleMeshSurface:
    """Deform a bind-pose surface using explicit per-vertex joint weights.

    Each influence is {"joint": name, "weight": nonnegative_number}. Bind and
    current transform records use global_position_m, global_rotation_xyzw and
    global_scale. Influence weights must sum to one per vertex. The operation
    uses conventional linear-blend skinning in a shared model coordinate frame.
    """
    if not isinstance(bind_surface, TriangleMeshSurface):
        raise SurfaceSkinningError("bind_surface must be a validated TriangleMeshSurface")
    if not isinstance(vertex_influences, list) or len(vertex_influences) != len(bind_surface.vertices_m):
        raise SurfaceSkinningError("vertex_influences must contain one influence list per vertex")
    bind = _transform_map(bind_global_transforms, "bind_global_transforms")
    current = _transform_map(current_global_transforms, "current_global_transforms")
    if set(bind) != set(current):
        raise SurfaceSkinningError("bind and current transforms must contain the same joint names")

    posed_vertices = []
    for vertex_index, (vertex, influences) in enumerate(zip(bind_surface.vertices_m, vertex_influences)):
        if not isinstance(influences, list) or not 1 <= len(influences) <= 8:
            raise SurfaceSkinningError(f"vertex_influences[{vertex_index}] must contain 1 to 8 influences")
        total_weight = 0.0
        posed = [0.0, 0.0, 0.0]
        for influence_index, influence in enumerate(influences):
            if not isinstance(influence, dict):
                raise SurfaceSkinningError(f"vertex {vertex_index} influence {influence_index} must be an object")
            joint = influence.get("joint")
            weight = influence.get("weight")
            if not isinstance(joint, str) or joint not in bind:
                raise SurfaceSkinningError(f"vertex {vertex_index} references an unknown joint")
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise SurfaceSkinningError(f"vertex {vertex_index} weights must be finite and nonnegative")
            try:
                weight = float(weight)
            except OverflowError as exc:
                raise SurfaceSkinningError(f"vertex {vertex_index} weights must be finite and nonnegative") from exc
            if not math.isfinite(weight) or weight < 0.0 or weight > 1.0:
                raise SurfaceSkinningError(f"vertex {vertex_index} weights must be finite and nonnegative")
            bind_position, bind_rotation, bind_scale = bind[joint]
            current_position, current_rotation, current_scale = current[joint]
            relative = tuple((vertex[axis] - bind_position[axis]) / bind_scale for axis in range(3))
            inverse_bind_rotation = (-bind_rotation[0], -bind_rotation[1], -bind_rotation[2], bind_rotation[3])
            joint_local = _rotate(inverse_bind_rotation, relative)
            posed_offset = _rotate(current_rotation, tuple(value * current_scale for value in joint_local))
            for axis in range(3):
                posed[axis] += weight * (current_position[axis] + posed_offset[axis])
            total_weight += weight
        if abs(total_weight - 1.0) > 1e-5:
            raise SurfaceSkinningError(f"vertex {vertex_index} influence weights must sum to one")
        posed_vertices.append(posed)
    try:
        return build_triangle_mesh_surface(posed_vertices, [list(face) for face in bind_surface.triangles])
    except SurfaceGeometryError as exc:
        raise SurfaceSkinningError(f"skinning produced invalid surface geometry: {exc}") from exc


def skin_surface_and_refit_bvh(
    bind_surface: TriangleMeshSurface,
    vertex_influences: list[list[dict]],
    bind_global_transforms: list[dict],
    current_global_transforms: list[dict],
    bind_bvh,
):
    """Skin a surface and refit its matching BVH as one validated operation.

    The supplied BVH must have been built from this exact bind surface. This
    prevents accidentally applying a hierarchy from another mesh that merely
    happens to share the same triangle indices.
    """
    from app.ai.surface_bvh import (
        TriangleMeshBVH,
        refit_triangle_mesh_bvh,
    )

    if not isinstance(bind_bvh, TriangleMeshBVH):
        raise SurfaceSkinningError("bind_bvh must be a validated TriangleMeshBVH")
    if bind_bvh.surface != bind_surface:
        raise SurfaceSkinningError("bind_bvh must reference the exact bind surface")

    posed_surface = skin_surface_linear_blend(
        bind_surface,
        vertex_influences,
        bind_global_transforms,
        current_global_transforms,
    )
    try:
        posed_bvh = refit_triangle_mesh_bvh(bind_bvh, posed_surface)
    except SurfaceGeometryError as exc:
        raise SurfaceSkinningError(f"could not refit BVH for posed surface: {exc}") from exc
    return posed_surface, posed_bvh
