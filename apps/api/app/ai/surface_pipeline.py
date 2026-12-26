"""Composed sandbox pipeline for skinning and bone-clearance correction."""
from __future__ import annotations

from app.ai.surface_bvh import (
    TriangleMeshBVH,
    refit_triangle_mesh_bvh,
)
from app.ai.surface_collision import (
    SurfaceGeometryError,
    TriangleMeshSurface,
)
from app.ai.surface_constraints import (
    SurfaceConstraintError,
    constrain_surface_clearance,
)
from app.ai.surface_skinning import (
    SurfaceSkinningError,
    skin_surface_linear_blend,
)


class SurfacePipelineError(ValueError):
    """Raised when the composed surface-deformation pipeline is invalid."""


def skin_and_constrain_surface(
    bind_surface: TriangleMeshSurface,
    vertex_influences: list[list[dict]],
    bind_global_transforms: list[dict],
    current_global_transforms: list[dict],
    bind_bvh: TriangleMeshBVH,
    bone_bvh: TriangleMeshBVH,
    outward_directions,
    *,
    minimum_clearance_m: float = 0.005,
) -> tuple[TriangleMeshSurface, TriangleMeshBVH, dict]:
    """Skin, enforce one-sided bone clearance, then refit the final surface BVH.

    All geometry, transforms, and direction vectors must share one meter-space
    model coordinate frame. The bind BVH must reference the exact bind surface.
    The returned BVH always references the final constrained surface.
    """
    if not isinstance(bind_surface, TriangleMeshSurface):
        raise SurfacePipelineError("bind_surface must be a validated TriangleMeshSurface")
    if not isinstance(bind_bvh, TriangleMeshBVH):
        raise SurfacePipelineError("bind_bvh must be a validated TriangleMeshBVH")
    if bind_bvh.surface != bind_surface:
        raise SurfacePipelineError("bind_bvh must reference the exact bind surface")
    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise SurfacePipelineError("bone_bvh must be a validated TriangleMeshBVH")

    try:
        posed_surface = skin_surface_linear_blend(
            bind_surface,
            vertex_influences,
            bind_global_transforms,
            current_global_transforms,
        )
        constrained_surface, report = constrain_surface_clearance(
            posed_surface,
            bone_bvh,
            outward_directions,
            minimum_clearance_m=minimum_clearance_m,
        )
        final_bvh = refit_triangle_mesh_bvh(bind_bvh, constrained_surface)
    except (SurfaceSkinningError, SurfaceConstraintError, SurfaceGeometryError) as exc:
        raise SurfacePipelineError(str(exc)) from exc

    return constrained_surface, final_bvh, report
