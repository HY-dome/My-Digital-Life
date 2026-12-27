import pytest

from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.surface_bvh import build_triangle_mesh_bvh
from app.ai.tendon_wrap_path import (
    TendonWrapPathError,
    build_tendon_wrap_candidate,
    classify_tendon_contact_transition,
)


def triangle_bvh():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )
    return build_triangle_mesh_bvh(surface)


def test_builds_discrete_surface_edge_route_between_two_free_anchors():
    report = build_tendon_wrap_candidate(
        [0.2, 0.2, 1], [0.6, 0.2, 1], triangle_bvh()
    )
    assert report["status"] == "discrete_mesh_edge_candidate"
    assert report["surface_contact_start_m"] == pytest.approx([0.2, 0.2, 0])
    assert report["surface_contact_end_m"] == pytest.approx([0.6, 0.2, 0])
    assert report["path_points_m"][0] == pytest.approx([0.2, 0.2, 1])
    assert report["path_points_m"][-1] == pytest.approx([0.6, 0.2, 1])
    assert report["path_length_m"] > 2
    assert len(report["surface_route_vertex_indices"]) >= 1
    assert any("不是连续曲面测地线" in item for item in report["limitations"])


def test_rejects_free_segment_that_hits_surface_before_projection():
    with pytest.raises(TendonWrapPathError, match="首次表面接触"):
        build_tendon_wrap_candidate(
            [-0.2, 0.2, 1], [0.6, 0.2, 1], triangle_bvh()
        )


def test_rejects_invalid_anchors_and_vertex_budget():
    bvh = triangle_bvh()
    with pytest.raises(TendonWrapPathError, match="必须不同"):
        build_tendon_wrap_candidate([0, 0, 1], [0, 0, 1], bvh)
    with pytest.raises(TendonWrapPathError, match="预算"):
        build_tendon_wrap_candidate(
            [0.2, 0.2, 1], [0.6, 0.2, 1], bvh,
            maximum_mesh_vertices=3,
        )


def test_contact_transition_distinguishes_engage_stick_slide_and_release():
    assert classify_tendon_contact_transition(None, None)["status"] == "contact_inactive"
    assert classify_tendon_contact_transition(None, [0, 0, 0])["status"] == "contact_engaged_candidate"
    assert classify_tendon_contact_transition([0, 0, 0], None)["status"] == "contact_disengaged_candidate"
    assert classify_tendon_contact_transition([0, 0, 0], [0.00001, 0, 0])["status"] == "contact_sticking_candidate"
    sliding = classify_tendon_contact_transition([0, 0, 0], [0.01, 0, 0])
    assert sliding["status"] == "contact_sliding_candidate"
    assert sliding["contact_point_displacement_m"] == pytest.approx(0.01)


def test_contact_transition_rejects_invalid_tolerance_and_coordinates():
    with pytest.raises(TendonWrapPathError, match="movement_tolerance"):
        classify_tendon_contact_transition([0, 0, 0], [1, 0, 0], movement_tolerance_m=-1)
    with pytest.raises(TendonWrapPathError, match="finite"):
        classify_tendon_contact_transition([0, 0, 0], [float("nan"), 0, 0])
