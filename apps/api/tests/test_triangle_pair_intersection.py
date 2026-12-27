import pytest

from app.ai.surface_collision import SurfaceGeometryError, build_triangle_mesh_surface
from app.ai.triangle_pair_intersection import classify_triangle_pair


def make_pair(first, second):
    vertices = first + second
    return build_triangle_mesh_surface(vertices, [[0, 1, 2], [3, 4, 5]])


def test_parallel_separated_triangles_are_separated():
    surface = make_pair(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 0, 1], [1, 0, 1], [0, 1, 1]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "separated"
    assert result["reason"] == "separating_axis_found"


def test_non_coplanar_crossing_triangles_are_intersecting():
    surface = make_pair(
        [[0, 0, 0], [2, 0, 0], [0, 2, 0]],
        [[0.5, 0.5, -1], [0.5, 0.5, 1], [1.5, 0.5, 0]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"


def test_coplanar_overlapping_triangles_are_intersecting():
    surface = make_pair(
        [[0, 0, 0], [2, 0, 0], [0, 2, 0]],
        [[0.25, 0.25, 0], [1.5, 0.25, 0], [0.25, 1.5, 0]],
    )
    assert classify_triangle_pair(surface, 0, 1)["status"] == "intersecting"


def test_coplanar_disjoint_triangles_are_separated():
    surface = make_pair(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[2, 2, 0], [3, 2, 0], [2, 3, 0]],
    )
    assert classify_triangle_pair(surface, 0, 1)["status"] == "separated"


def test_boundary_touch_is_reported_as_intersection_not_penetration():
    surface = make_pair(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[1, 0, 0], [2, 0, 0], [1, 1, 0]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert "边界接触" in result["limitations"][0]


def test_gap_inside_tolerance_band_is_indeterminate():
    surface = make_pair(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 0, 1e-13], [1, 0, 1e-13], [0, 1, 1e-13]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "indeterminate"
    assert result["reason"] == "gap_within_tolerance_band"


def test_shared_topological_edge_is_resolved_when_only_edge_contact_exists():
    vertices = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0]]
    surface = build_triangle_mesh_surface(vertices, [[0, 1, 2], [1, 0, 3]])
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_vertex_count"] == 2
    assert result["shared_feature_resolution"] == "resolved_shared_edge_only"
    assert result["shared_feature_extra_overlap"] is False


def test_coplanar_shared_edge_on_opposite_sides_resolves_to_edge_contact():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0]],
        [[0, 1, 2], [1, 0, 3]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "resolved_shared_edge_only"
    assert result["shared_feature_extra_overlap"] is False


def test_coplanar_shared_edge_on_same_side_reports_extra_overlap():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0.5, 1, 0]],
        [[0, 1, 2], [1, 0, 3]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "shared_edge_extra_overlap"
    assert result["shared_feature_extra_overlap"] is True


def test_non_coplanar_shared_edge_resolves_to_edge_only_contact():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [1, 0, 3]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "resolved_shared_edge_only"
    assert result["shared_feature_extra_overlap"] is False


def test_duplicate_triangle_face_is_definite_overlap():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2], [2, 1, 0]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_vertex_count"] == 3
    assert result["shared_feature_resolution"] == "duplicate_face_overlap"
    assert result["shared_feature_extra_overlap"] is True


def test_coplanar_shared_vertex_with_disjoint_wedges_is_resolved():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]],
        [[0, 1, 2], [0, 3, 4]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "resolved_shared_vertex_only"
    assert result["shared_feature_extra_overlap"] is False


def test_coplanar_shared_vertex_with_overlapping_wedges_is_detected():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [2, 0, 0], [0, 2, 0], [1.5, 0.5, 0], [0.5, 1.5, 0]],
        [[0, 1, 2], [0, 3, 4]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "shared_vertex_extra_overlap"
    assert result["shared_feature_extra_overlap"] is True


def test_non_coplanar_shared_vertex_wedges_cross_along_intersection_ray():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 3, 4]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "shared_vertex_extra_overlap"
    assert result["shared_feature_extra_overlap"] is True


def test_non_coplanar_shared_vertex_wedges_meet_only_at_vertex():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 3, 4]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "intersecting"
    assert result["shared_feature_resolution"] == "resolved_shared_vertex_only"
    assert result["shared_feature_extra_overlap"] is False


def test_nearly_collinear_triangle_pair_is_indeterminate():
    surface = make_pair(
        [[0, 0, 0], [1, 0, 0], [2, 1e-7, 0]],
        [[0, 0, 1], [1, 0, 1], [0, 1, 1]],
    )
    result = classify_triangle_pair(surface, 0, 1)
    assert result["status"] == "indeterminate"
    assert result["reason"] == "degenerate_or_ill_conditioned_triangle"


def test_invalid_face_indices_are_rejected():
    surface = make_pair(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 0, 1], [1, 0, 1], [0, 1, 1]],
    )
    with pytest.raises(SurfaceGeometryError, match="out of range"):
        classify_triangle_pair(surface, 0, 2)
