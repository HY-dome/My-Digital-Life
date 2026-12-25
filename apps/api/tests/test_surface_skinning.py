import pytest

from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.surface_bvh import build_triangle_mesh_bvh, closest_point_on_bvh
from app.ai.surface_skinning import (
    SurfaceSkinningError,
    skin_surface_linear_blend,
    skin_surface_and_refit_bvh,
)


def _transforms(position, rotation=(0, 0, 0, 1), scale=1.0):
    return [{
        "name": "root",
        "global_position_m": position,
        "global_rotation_xyzw": rotation,
        "global_scale": scale,
    }]


def _surface():
    return build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )


def test_linear_blend_skinning_identity_preserves_bind_surface():
    surface = _surface()
    influences = [[{"joint": "root", "weight": 1.0}] for _ in surface.vertices_m]
    result = skin_surface_linear_blend(surface, influences, _transforms([0, 0, 0]), _transforms([0, 0, 0]))
    assert result.vertices_m == surface.vertices_m
    assert result.triangles == surface.triangles


def test_linear_blend_skinning_applies_joint_translation_and_rotation():
    surface = _surface()
    influences = [[{"joint": "root", "weight": 1.0}] for _ in surface.vertices_m]
    result = skin_surface_linear_blend(
        surface, influences, _transforms([0, 0, 0]),
        _transforms([2, 3, 0], (0, 0, 2**-0.5, 2**-0.5)),
    )
    assert result.vertices_m[0] == pytest.approx((2, 3, 0))
    assert result.vertices_m[1] == pytest.approx((2, 4, 0))
    assert result.vertices_m[2] == pytest.approx((1, 3, 0))


def test_linear_blend_skinning_uses_bind_pose_transform():
    surface = _surface()
    influences = [[{"joint": "root", "weight": 1.0}] for _ in surface.vertices_m]
    bind = _transforms([1, 0, 0])
    current = _transforms([2, 0, 0])
    result = skin_surface_linear_blend(surface, influences, bind, current)
    for actual, expected in zip(result.vertices_m, ((1, 0, 0), (2, 0, 0), (1, 1, 0))):
        assert actual == pytest.approx(expected)


def test_linear_blend_skinning_rejects_bad_weights_and_unknown_joints():
    surface = _surface()
    with pytest.raises(SurfaceSkinningError, match="sum to one"):
        skin_surface_linear_blend(
            surface, [[{"joint": "root", "weight": 0.5}]] * 3,
            _transforms([0, 0, 0]), _transforms([0, 0, 0]),
        )
    with pytest.raises(SurfaceSkinningError, match="unknown joint"):
        skin_surface_linear_blend(
            surface, [[{"joint": "missing", "weight": 1.0}]] * 3,
            _transforms([0, 0, 0]), _transforms([0, 0, 0]),
        )


def test_linear_blend_skinning_rejects_incompatible_joint_sets():
    surface = _surface()
    influences = [[{"joint": "root", "weight": 1.0}] for _ in surface.vertices_m]
    with pytest.raises(SurfaceSkinningError, match="same joint names"):
        skin_surface_linear_blend(
            surface, influences, _transforms([0, 0, 0]),
            [{"name": "other", "global_position_m": [0, 0, 0],
              "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1.0}],
        )


def test_linear_blend_skinning_blends_multiple_joint_transforms():
    surface = _surface()
    bind = [
        {"name": "root", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1.0},
        {"name": "child", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1.0},
    ]
    current = [
        {"name": "root", "global_position_m": [2, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1.0},
        {"name": "child", "global_position_m": [0, 2, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1.0},
    ]
    influences = [
        [{"joint": "root", "weight": 0.5}, {"joint": "child", "weight": 0.5}]
        for _ in surface.vertices_m
    ]
    result = skin_surface_linear_blend(surface, influences, bind, current)
    assert result.vertices_m[0] == pytest.approx((1, 1, 0))
    assert result.vertices_m[1] == pytest.approx((2, 1, 0))
    assert result.vertices_m[2] == pytest.approx((1, 2, 0))


def test_skinning_updates_surface_and_bvh_as_one_operation():
    surface = _surface()
    influences = [[{"joint": "root", "weight": 1.0}] for _ in surface.vertices_m]
    bind = _transforms([0, 0, 0])
    current = _transforms([0, 0, 2])
    bind_bvh = build_triangle_mesh_bvh(surface, leaf_size=1)

    posed_surface, posed_bvh = skin_surface_and_refit_bvh(
        surface, influences, bind, current, bind_bvh
    )

    assert posed_bvh.surface == posed_surface
    assert posed_surface.vertices_m[0] == pytest.approx((0, 0, 2))
    nearest = closest_point_on_bvh(posed_bvh, [0.2, 0.2, 3])
    assert nearest["point_m"] == pytest.approx((0.2, 0.2, 2))
    assert nearest["distance_m"] == pytest.approx(1.0)


def test_skinning_and_bvh_refit_rejects_bvh_from_different_bind_surface():
    surface = _surface()
    other_surface = build_triangle_mesh_surface(
        [[0, 0, 1], [1, 0, 1], [0, 1, 1]],
        [[0, 1, 2]],
    )
    influences = [[{"joint": "root", "weight": 1.0}] for _ in surface.vertices_m]
    with pytest.raises(SurfaceSkinningError, match="exact bind surface"):
        skin_surface_and_refit_bvh(
            surface, influences, _transforms([0, 0, 0]),
            _transforms([0, 0, 1]), build_triangle_mesh_bvh(other_surface)
        )
