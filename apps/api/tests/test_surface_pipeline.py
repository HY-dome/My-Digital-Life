import pytest

from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.surface_bvh import build_triangle_mesh_bvh, closest_point_on_bvh
from app.ai.surface_pipeline import SurfacePipelineError, skin_and_constrain_surface


def _transforms(z):
    return [{
        "name": "root",
        "global_position_m": [0, 0, z],
        "global_rotation_xyzw": [0, 0, 0, 1],
        "global_scale": 1.0,
    }]


def _triangle(z):
    return build_triangle_mesh_surface(
        [[0.1, 0.1, z], [0.8, 0.1, z], [0.1, 0.8, z]],
        [[0, 1, 2]],
    )


def test_pipeline_skins_constrains_and_refits_final_surface_bvh():
    bind_surface = _triangle(0.1)
    bone_surface = build_triangle_mesh_surface(
        [[-1, -1, 0], [2, -1, 0], [-1, 2, 0]],
        [[0, 1, 2]],
    )
    influences = [[{"joint": "root", "weight": 1.0}] for _ in bind_surface.vertices_m]

    final_surface, final_bvh, report = skin_and_constrain_surface(
        bind_surface,
        influences,
        _transforms(0),
        _transforms(-0.095),
        build_triangle_mesh_bvh(bind_surface),
        build_triangle_mesh_bvh(bone_surface),
        [[0, 0, 1]] * 3,
        minimum_clearance_m=0.01,
    )

    expected_vertices = [(0.1, 0.1, 0.01), (0.8, 0.1, 0.01), (0.1, 0.8, 0.01)]
    for actual, expected in zip(final_surface.vertices_m, expected_vertices):
        assert actual == pytest.approx(expected)
    assert final_bvh.surface == final_surface
    assert report["corrected_vertex_count"] == 3
    nearest = closest_point_on_bvh(final_bvh, [0.2, 0.2, 0.02])
    assert nearest["point_m"] == pytest.approx((0.2, 0.2, 0.01))


def test_pipeline_keeps_surface_unchanged_when_clearance_is_already_satisfied():
    bind_surface = _triangle(0.1)
    bone_surface = build_triangle_mesh_surface(
        [[-1, -1, 0], [2, -1, 0], [-1, 2, 0]],
        [[0, 1, 2]],
    )
    influences = [[{"joint": "root", "weight": 1.0}] for _ in bind_surface.vertices_m]

    final_surface, final_bvh, report = skin_and_constrain_surface(
        bind_surface, influences, _transforms(0), _transforms(0),
        build_triangle_mesh_bvh(bind_surface), build_triangle_mesh_bvh(bone_surface),
        [[0, 0, 1]] * 3, minimum_clearance_m=0.01,
    )

    assert final_surface == bind_surface
    assert final_bvh.surface == final_surface
    assert report["corrected_vertex_count"] == 0
    assert report["maximum_correction_m"] == 0.0


def test_pipeline_rejects_bvh_from_another_bind_surface():
    bind_surface = _triangle(0.1)
    other_surface = _triangle(0.2)
    bone_surface = _triangle(0)
    influences = [[{"joint": "root", "weight": 1.0}] for _ in bind_surface.vertices_m]

    with pytest.raises(SurfacePipelineError, match="exact bind surface"):
        skin_and_constrain_surface(
            bind_surface, influences, _transforms(0), _transforms(0),
            build_triangle_mesh_bvh(other_surface), build_triangle_mesh_bvh(bone_surface),
            [[0, 0, 1]] * 3,
        )
