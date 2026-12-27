import pytest

from app.ai.surface_bvh import build_triangle_mesh_bvh
from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.surface_constraints import (
    SurfaceConstraintError,
    constrain_surface_clearance,
)


def bone_surface():
    return build_triangle_mesh_surface(
        [[-1, -1, 0], [2, -1, 0], [-1, 2, 0]],
        [[0, 1, 2]],
    )


def soft_surface():
    return build_triangle_mesh_surface(
        [[0.1, 0.1, 0.001], [0.8, 0.1, 0.02], [0.1, 0.8, 0.03]],
        [[0, 1, 2]],
    )


def test_clearance_constraint_pushes_only_vertices_below_requested_gap():
    surface = soft_surface()
    bone_bvh = build_triangle_mesh_bvh(bone_surface())
    constrained, report = constrain_surface_clearance(
        surface,
        bone_bvh,
        [[0, 0, 1]] * 3,
        minimum_clearance_m=0.01,
    )
    assert constrained.vertices_m[0] == pytest.approx((0.1, 0.1, 0.01))
    assert constrained.vertices_m[1] == pytest.approx(surface.vertices_m[1])
    assert constrained.vertices_m[2] == pytest.approx(surface.vertices_m[2])
    assert report["corrected_vertex_count"] == 1
    assert report["maximum_correction_m"] == pytest.approx(0.009)
    assert report["vertex_corrections"][0]["signed_gap_after_m"] == pytest.approx(0.01)


def test_clearance_constraint_uses_supplied_outward_direction_for_negative_gap():
    surface = build_triangle_mesh_surface(
        [[0.1, 0.1, -0.01], [0.8, 0.1, 0.02], [0.1, 0.8, 0.03]],
        [[0, 1, 2]],
    )
    constrained, report = constrain_surface_clearance(
        surface,
        build_triangle_mesh_bvh(bone_surface()),
        [[0, 0, 1]] * 3,
        minimum_clearance_m=0.005,
    )
    assert constrained.vertices_m[0][2] == pytest.approx(0.005)
    assert report["vertex_corrections"][0]["signed_gap_before_m"] == pytest.approx(-0.01)


def test_clearance_constraint_rejects_invalid_directions_and_clearance():
    surface = soft_surface()
    bvh = build_triangle_mesh_bvh(bone_surface())
    with pytest.raises(SurfaceConstraintError, match="one direction per"):
        constrain_surface_clearance(surface, bvh, [[0, 0, 1]])
    with pytest.raises(SurfaceConstraintError, match="non-zero"):
        constrain_surface_clearance(surface, bvh, [[0, 0, 0]] * 3)
    with pytest.raises(SurfaceConstraintError, match="between 0 and 1"):
        constrain_surface_clearance(surface, bvh, [[0, 0, 1]] * 3, minimum_clearance_m=float("nan"))
    with pytest.raises(SurfaceConstraintError, match="between 0 and 1"):
        constrain_surface_clearance(surface, bvh, [[0, 0, 1]] * 3, minimum_clearance_m=2.0)
