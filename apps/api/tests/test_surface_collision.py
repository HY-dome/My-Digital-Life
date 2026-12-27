import pytest

from app.ai.surface_collision import (
    SurfaceGeometryError,
    build_triangle_mesh_surface,
    closest_point_on_surface,
    segment_surface_intersection,
)


def triangle_surface():
    return build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )


def test_closest_point_projects_to_triangle_interior_with_barycentric_weights():
    result = closest_point_on_surface(triangle_surface(), [0.25, 0.25, 2])
    assert result["face_index"] == 0
    assert result["point_m"] == pytest.approx([0.25, 0.25, 0])
    assert result["distance_m"] == pytest.approx(2)
    assert result["barycentric"] == pytest.approx([0.5, 0.25, 0.25])
    assert result["normal_xyz"] == pytest.approx([0, 0, 1])


def test_closest_point_handles_vertex_and_edge_regions():
    surface = triangle_surface()
    vertex = closest_point_on_surface(surface, [-1, -1, 0])
    edge = closest_point_on_surface(surface, [0.5, -1, 0])
    assert vertex["point_m"] == pytest.approx([0, 0, 0])
    assert vertex["barycentric"] == pytest.approx([1, 0, 0])
    assert edge["point_m"] == pytest.approx([0.5, 0, 0])
    assert edge["barycentric"] == pytest.approx([0.5, 0.5, 0])


def test_segment_surface_intersection_returns_first_hit_on_segment():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [0, 1, 1]],
        [[0, 1, 2], [3, 4, 5]],
    )
    hit = segment_surface_intersection(surface, [0.2, 0.2, 2], [0.2, 0.2, -1])
    assert hit["face_index"] == 1
    assert hit["fraction"] == pytest.approx(1 / 3)
    assert hit["point_m"] == pytest.approx([0.2, 0.2, 1])


def test_segment_surface_intersection_returns_none_for_clear_segment():
    assert segment_surface_intersection(triangle_surface(), [2, 2, 2], [2, 2, -2]) is None


def test_surface_rejects_invalid_indices_degenerate_faces_and_non_finite_vertices():
    with pytest.raises(SurfaceGeometryError, match="out-of-range"):
        build_triangle_mesh_surface([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 3]])
    with pytest.raises(SurfaceGeometryError, match="degenerate"):
        build_triangle_mesh_surface([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 1, 2]])
    with pytest.raises(SurfaceGeometryError, match="finite"):
        build_triangle_mesh_surface([[0, 0, 0], [1, 0, 0], [0, float("nan"), 0]], [[0, 1, 2]])


def test_segment_query_rejects_zero_length_segment():
    with pytest.raises(SurfaceGeometryError, match="different"):
        segment_surface_intersection(triangle_surface(), [0, 0, 0], [0, 0, 0])


def test_segment_coplanar_crossing_detects_overlap():
    hit = segment_surface_intersection(
        triangle_surface(), [-0.5, 0.25, 0], [0.75, 0.25, 0]
    )
    assert hit is not None
    assert hit["fraction"] == pytest.approx(0.4)
    assert hit["point_m"] == pytest.approx([0, 0.25, 0])
    assert hit["barycentric"] == pytest.approx([0.75, 0, 0.25])


def test_segment_coplanar_inside_triangle_is_detected_at_start():
    hit = segment_surface_intersection(
        triangle_surface(), [0.1, 0.1, 0], [0.2, 0.1, 0]
    )
    assert hit is not None
    assert hit["fraction"] == pytest.approx(0)
    assert hit["point_m"] == pytest.approx([0.1, 0.1, 0])


def test_segment_coplanar_outside_triangle_remains_clear():
    assert segment_surface_intersection(
        triangle_surface(), [1.1, 1.1, 0], [1.5, 1.1, 0]
    ) is None


def test_segment_parallel_above_triangle_does_not_report_intersection():
    assert segment_surface_intersection(
        triangle_surface(), [-0.5, 0.25, 1e-5], [0.75, 0.25, 1e-5]
    ) is None


def test_segment_touching_triangle_edge_is_detected():
    hit = segment_surface_intersection(
        triangle_surface(), [-0.5, 0, 0], [0.5, 0, 0]
    )
    assert hit is not None
    assert hit["fraction"] == pytest.approx(0.5)
    assert hit["point_m"] == pytest.approx([0, 0, 0])

def test_segment_coplanar_endpoint_touching_triangle_vertex_is_detected():
    hit = segment_surface_intersection(
        triangle_surface(), [-1, -1, 0], [0, 0, 0]
    )
    assert hit is not None
    assert hit["fraction"] == pytest.approx(1.0)
    assert hit["point_m"] == pytest.approx([0, 0, 0])
    assert hit["barycentric"] == pytest.approx([1, 0, 0])


def test_segment_coplanar_entry_fraction_is_consistent_when_direction_is_reversed():
    forward = segment_surface_intersection(
        triangle_surface(), [-0.5, 0.25, 0], [0.75, 0.25, 0]
    )
    reverse = segment_surface_intersection(
        triangle_surface(), [0.75, 0.25, 0], [-0.5, 0.25, 0]
    )
    assert forward is not None and reverse is not None
    assert forward["fraction"] == pytest.approx(0.4)
    assert reverse["fraction"] == pytest.approx(0.0)
    assert forward["point_m"] == pytest.approx([0, 0.25, 0])
    assert reverse["point_m"] == pytest.approx([0.75, 0.25, 0])
