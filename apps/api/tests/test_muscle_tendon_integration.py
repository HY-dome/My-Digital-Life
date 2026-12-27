"""肌肉动力学消费肌腱路径候选的边界验证。"""
import pytest

from app.ai.muscle_dynamics import (
    MuscleDynamicsError,
    _resolve_tendon_path_override,
)


def test_resolves_discrete_tendon_path_only_when_endpoints_match():
    report = {
        "status": "discrete_mesh_edge_candidate",
        "path_points_m": [[0, 0, 0], [0.5, 0.25, 0], [1, 0, 0]],
    }
    points, metadata = _resolve_tendon_path_override(report, [0, 0, 0], [1, 0, 0])
    assert points == report["path_points_m"]
    assert metadata["source"] == "external_tendon_geometry_candidate"
    assert metadata["candidate_status"] == "discrete_mesh_edge_candidate"
    assert metadata["search_complete"] is None


def test_resolves_generated_corridor_candidate_and_preserves_bounded_search_status():
    report = {
        "status": "generated_corridor_path_candidate",
        "search_complete": False,
        "selected_candidate": {
            "status": "continuous_face_corridor_candidate",
            "path_points_m": [[0, 0, 0], [0.5, 0.5, 0], [1, 0, 0]],
        },
    }
    _, metadata = _resolve_tendon_path_override(report, [0, 0, 0], [1, 0, 0])
    assert metadata["report_status"] == "generated_corridor_path_candidate"
    assert metadata["candidate_status"] == "continuous_face_corridor_candidate"
    assert metadata["search_complete"] is False


@pytest.mark.parametrize("report", [
    None,
    {},
    {"status": "no_corridor_candidate"},
    {"status": "generated_corridor_path_candidate", "selected_candidate": None},
])
def test_rejects_missing_or_non_candidate_tendon_path_reports(report):
    with pytest.raises(MuscleDynamicsError):
        _resolve_tendon_path_override(report, [0, 0, 0], [1, 0, 0])


def test_rejects_tendon_path_endpoint_mismatch_and_duplicate_points():
    with pytest.raises(MuscleDynamicsError, match="start"):
        _resolve_tendon_path_override(
            {"status": "discrete_mesh_edge_candidate", "path_points_m": [[0.1, 0, 0], [1, 0, 0]]},
            [0, 0, 0], [1, 0, 0],
        )
    with pytest.raises(MuscleDynamicsError, match="duplicate"):
        _resolve_tendon_path_override(
            {"status": "discrete_mesh_edge_candidate", "path_points_m": [[0, 0, 0], [0, 0, 0], [1, 0, 0]]},
            [0, 0, 0], [1, 0, 0],
        )


def test_rejects_invalid_path_coordinates_and_search_status():
    with pytest.raises(MuscleDynamicsError, match="finite"):
        _resolve_tendon_path_override(
            {"status": "discrete_mesh_edge_candidate", "path_points_m": [[0, 0, 0], [float("nan"), 0, 0]]},
            [0, 0, 0], [1, 0, 0],
        )
    with pytest.raises(MuscleDynamicsError, match="search_complete"):
        _resolve_tendon_path_override(
            {
                "status": "generated_corridor_path_candidate",
                "search_complete": "yes",
                "selected_candidate": {
                    "status": "continuous_face_corridor_candidate",
                    "path_points_m": [[0, 0, 0], [1, 0, 0]],
                },
            },
            [0, 0, 0], [1, 0, 0],
        )


def test_complete_tendon_path_chain_is_accepted_for_muscle_length_input():
    from app.ai.surface_collision import build_triangle_mesh_surface
    from app.ai.surface_bvh import build_triangle_mesh_bvh
    from app.ai.tendon_wrap_path import build_tendon_path_chain_candidate
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )
    report = build_tendon_path_chain_candidate(
        [0.2, 0.2, 1], [0.6, 0.2, 1], build_triangle_mesh_bvh(surface),
    )
    points, metadata = _resolve_tendon_path_override(report, [0.2, 0.2, 1], [0.6, 0.2, 1])
    assert points[0] == [0.2, 0.2, 1]
    assert points[-1] == [0.6, 0.2, 1]
    assert metadata["report_status"] == "generated_tendon_path_chain_candidate"
    assert metadata["candidate_status"] == "continuous_surface_with_free_segments_candidate"
    assert metadata["search_complete"] is True

