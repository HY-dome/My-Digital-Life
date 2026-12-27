# 肌腱绕骨离散候选与接触状态的边界测试。
import pytest

from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.surface_bvh import build_triangle_mesh_bvh
from app.ai.tendon_wrap_path import (
    TendonWrapPathError,
    build_tendon_wrap_candidate,
    search_tendon_surface_corridors,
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


def test_rejects_invalid_anchors_and_vertex_budget():
    bvh = triangle_bvh()
    with pytest.raises(TendonWrapPathError, match="必须不同"):
        build_tendon_wrap_candidate([0, 0, 1], [0, 0, 1], bvh)
    larger_surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]],
        [[0, 1, 2], [1, 3, 2]],
    )
    larger_bvh = build_triangle_mesh_bvh(larger_surface)
    with pytest.raises(TendonWrapPathError, match="预算"):
        build_tendon_wrap_candidate(
            [0.2, 0.2, 1], [0.6, 0.2, 1], larger_bvh,
            maximum_mesh_vertices=3,
        )



def test_continuous_face_corridor_optimizes_crossing_inside_shared_edge():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]],
        [[0, 1, 2], [1, 3, 2]],
    )
    bvh = build_triangle_mesh_bvh(surface)
    from app.ai.tendon_wrap_path import build_tendon_surface_corridor_candidate
    report = build_tendon_surface_corridor_candidate(
        [0.1, 0.1, 0], [0.9, 0.9, 0], bvh, [0, 1]
    )
    assert report["status"] == "continuous_face_corridor_candidate"
    assert report["face_corridor"] == [0, 1]
    assert len(report["path_points_m"]) == 3
    crossing = report["path_points_m"][1]
    assert crossing[0] + crossing[1] == pytest.approx(1.0)
    assert report["path_length_m"] == pytest.approx(2 ** 0.5 * 0.8, abs=1e-7)
    assert len(report["crossing_stationarity_residuals"]) == 1
    assert report["maximum_crossing_stationarity_residual"] == pytest.approx(0.0, abs=1e-7)
    assert any("不保证全局最短测地线" in item for item in report["limitations"])


def test_continuous_face_corridor_rejects_non_adjacent_faces_and_outside_endpoint():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [2, 2, 0]],
        [[0, 1, 2], [1, 3, 2], [3, 4, 2]],
    )
    bvh = build_triangle_mesh_bvh(surface)
    from app.ai.tendon_wrap_path import build_tendon_surface_corridor_candidate
    with pytest.raises(TendonWrapPathError, match="共享且仅共享"):
        build_tendon_surface_corridor_candidate([0.1, 0.1, 0], [1.2, 1.5, 0], bvh, [0, 2])
    with pytest.raises(TendonWrapPathError, match="不在走廊端部"):
        build_tendon_surface_corridor_candidate([0.1, 0.1, 0], [0.4, 0.4, 0.1], bvh, [0, 1])




def test_generates_bounded_face_corridors_from_mesh_adjacency():
    from app.ai.tendon_wrap_path import generate_tendon_surface_corridors
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 1, 3], [0, 2, 3]],
    )
    report = generate_tendon_surface_corridors(
        build_triangle_mesh_bvh(surface), [0], [1, 2], maximum_corridors=4
    )
    assert report["status"] == "bounded_face_corridor_candidates"
    assert report["face_corridors"][0] == [0, 1]
    assert [0, 2] in report["face_corridors"]
    assert report["candidate_count"] == 2
    assert report["truncated"] is False


def test_face_corridor_generation_respects_expansion_budget_and_indices():
    from app.ai.tendon_wrap_path import generate_tendon_surface_corridors
    bvh = triangle_bvh()
    with pytest.raises(TendonWrapPathError, match="start_face_indices"):
        generate_tendon_surface_corridors(bvh, [], [0])
    with pytest.raises(TendonWrapPathError, match="越界"):
        generate_tendon_surface_corridors(bvh, [0], [1])
    with pytest.raises(TendonWrapPathError, match="maximum_expansions"):
        generate_tendon_surface_corridors(
            bvh, [0], [0], maximum_expansions=0
        )


def test_searches_multiple_supplied_corridors_and_selects_shortest_candidate():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 1, 3], [0, 2, 3]],
    )
    bvh = build_triangle_mesh_bvh(surface)
    result = search_tendon_surface_corridors(
        [0.6, 0.1, 0], [0, 0, 0], bvh, [[0, 1], [0, 2]]
    )
    assert result["status"] == "best_supplied_corridor_candidate"
    assert result["valid_candidate_count"] == 2
    lengths = [item["path_length_m"] for item in result["candidate_lengths_m"]]
    assert result["selected_candidate"]["path_length_m"] == pytest.approx(min(lengths))
    assert any("不构成全局最短" in item for item in result["limitations"])


def test_corridor_search_reports_rejected_candidates_and_enforces_budget():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [2, 2, 0]],
        [[0, 1, 2], [1, 3, 2], [3, 4, 2]],
    )
    bvh = build_triangle_mesh_bvh(surface)
    result = search_tendon_surface_corridors(
        [0.1, 0.1, 0], [0.6, 0.6, 0], bvh, [[0, 2], [0, 1]]
    )
    assert result["valid_candidate_count"] == 1
    assert result["rejected_candidates"][0]["candidate_index"] == 0
    with pytest.raises(TendonWrapPathError, match="数量超过"):
        search_tendon_surface_corridors(
            [0.1, 0.1, 0], [0.6, 0.6, 0], bvh, [[0, 1], [0, 1]], maximum_corridors=1
        )



def test_unified_tendon_surface_path_pipeline_generates_and_optimizes_corridor():
    from app.ai.tendon_wrap_path import build_tendon_surface_path_candidate
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]],
        [[0, 1, 2], [1, 3, 2]],
    )
    report = build_tendon_surface_path_candidate(
        [0.1, 0.1, 0], [0.9, 0.9, 0],
        build_triangle_mesh_bvh(surface), [0], [1],
    )
    assert report["status"] == "generated_corridor_path_candidate"
    assert report["generation"]["face_corridors"] == [[0, 1]]
    assert report["selected_candidate"]["face_corridor"] == [0, 1]
    assert report["search_complete"] is True
    assert len(report["selected_candidate"]["path_points_m"]) == 3



def test_unified_tendon_surface_path_pipeline_reports_invalid_geometry_candidates():
    from app.ai.tendon_wrap_path import build_tendon_surface_path_candidate
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]],
        [[0, 1, 2], [1, 3, 2]],
    )
    report = build_tendon_surface_path_candidate(
        [0.1, 0.1, 0.2], [0.9, 0.9, 0],
        build_triangle_mesh_bvh(surface), [0], [1],
    )
    assert report["status"] == "no_valid_geometry_candidate"
    assert report["search"] is None
    assert "不在走廊端部" in report["error"]


def test_unified_tendon_surface_path_pipeline_caps_search_candidates():
    from app.ai.tendon_wrap_path import build_tendon_surface_path_candidate
    bvh = triangle_bvh()
    with pytest.raises(TendonWrapPathError, match="maximum_corridors"):
        build_tendon_surface_path_candidate(
            [0.1, 0.1, 0], [0.2, 0.2, 0],
            bvh, [0], [0], maximum_corridors=65,
        )


def test_unified_tendon_surface_path_pipeline_reports_no_corridor():
    from app.ai.tendon_wrap_path import build_tendon_surface_path_candidate
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [3, 0, 0], [4, 0, 0], [3, 1, 0]],
        [[0, 1, 2], [3, 4, 5]],
    )
    report = build_tendon_surface_path_candidate(
        [0.1, 0.1, 0], [3.1, 0.1, 0],
        build_triangle_mesh_bvh(surface), [0], [1],
    )
    assert report["status"] == "no_corridor_candidate"
    assert report["search"] is None
    assert report["generation"]["candidate_count"] == 0



def test_tracks_same_barycentric_material_point_under_triangle_motion():
    from app.ai.tendon_wrap_path import track_tendon_surface_material_point
    report = track_tendon_surface_material_point(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 0, 1], [2, 0, 1], [0, 2, 1]],
        [0.2, 0.3, 0.5],
    )
    assert report["status"] == "barycentric_material_point_tracked"
    assert report["reference_point_m"] == pytest.approx([0.3, 0.5, 0])
    assert report["current_point_m"] == pytest.approx([0.6, 1.0, 1])
    assert report["world_displacement_m"] == pytest.approx([0.3, 0.5, 1])
    assert any("不等同于肌腱相对骨面的材料滑移" in item for item in report["limitations"])


def test_material_point_tracker_rejects_invalid_barycentric_coordinates_and_degenerate_face():
    from app.ai.tendon_wrap_path import track_tendon_surface_material_point
    triangle = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    with pytest.raises(TendonWrapPathError, match="总和为一"):
        track_tendon_surface_material_point(triangle, triangle, [0.2, 0.2, 0.2])
    with pytest.raises(TendonWrapPathError, match="退化"):
        track_tendon_surface_material_point(
            triangle, [[0, 0, 0], [1, 0, 0], [2, 0, 0]], [0.2, 0.3, 0.5]
        )



def test_relative_contact_motion_removes_rigid_bone_translation():
    from app.ai.tendon_wrap_path import compute_tendon_bone_relative_contact_motion
    report = compute_tendon_bone_relative_contact_motion(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 0, 2], [1, 0, 2], [0, 1, 2]],
        [0.2, 0.3, 0.5],
        [0.3, 0.5, 0.1], [0.3, 0.5, 2.1],
    )
    assert report["status"] == "relative_contact_kinematics_candidate"
    assert report["relative_displacement_m"] == pytest.approx([0, 0, 0])
    assert report["tangential_relative_displacement_length_m"] == pytest.approx(0)
    assert report["normal_relative_displacement_m"] == pytest.approx(0)



def test_relative_contact_motion_is_invariant_to_rigid_bone_rotation():
    from app.ai.tendon_wrap_path import compute_tendon_bone_relative_contact_motion
    reference = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    current = [[0, 0, 0], [0, 1, 0], [-1, 0, 0]]
    report = compute_tendon_bone_relative_contact_motion(
        reference, current, [0.2, 0.3, 0.5],
        [0.1, 0.2, 0.03], [-0.2, 0.1, 0.03],
    )
    assert report["coordinate_frame"] == "bone_triangle_corotational_material_frame"
    assert report["relative_displacement_m"] == pytest.approx([0, 0, 0], abs=1e-12)
    assert report["tangential_relative_displacement_length_m"] == pytest.approx(0, abs=1e-12)
    assert report["normal_relative_displacement_m"] == pytest.approx(0, abs=1e-12)


def test_relative_contact_motion_separates_tangent_and_normal_components():
    from app.ai.tendon_wrap_path import compute_tendon_bone_relative_contact_motion
    triangle = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    report = compute_tendon_bone_relative_contact_motion(
        triangle, triangle, [0.2, 0.3, 0.5],
        [0.3, 0.5, 0.1], [0.5, 0.5, 0.3],
    )
    assert report["relative_displacement_m"] == pytest.approx([0.2, 0, 0.2])
    assert report["tangential_relative_displacement_m"] == pytest.approx([0.2, 0, 0])
    assert report["tangential_relative_displacement_length_m"] == pytest.approx(0.2)
    assert report["normal_relative_displacement_m"] == pytest.approx(0.2)


def test_relative_contact_motion_rejects_degenerate_current_bone_triangle():
    from app.ai.tendon_wrap_path import compute_tendon_bone_relative_contact_motion
    reference = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    degenerate = [[0, 0, 0], [1, 0, 0], [2, 0, 0]]
    with pytest.raises(TendonWrapPathError, match="退化"):
        compute_tendon_bone_relative_contact_motion(
            reference, degenerate, [0.2, 0.3, 0.5],
            [0.3, 0.5, 0], [0.3, 0.5, 0],
        )



def test_contact_kinematic_state_classifies_separation_stick_slide_and_penetration():
    from app.ai.tendon_wrap_path import (
        classify_tendon_contact_kinematic_state,
        compute_tendon_bone_relative_contact_motion,
    )
    triangle = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    def report(current):
        return compute_tendon_bone_relative_contact_motion(
            triangle, triangle, [0.2, 0.3, 0.5],
            [0.3, 0.5, 0.0], current,
        )
    assert classify_tendon_contact_kinematic_state(report([0.3, 0.5, 0.0002]))["status"] == "separated_candidate"
    assert classify_tendon_contact_kinematic_state(report([0.3, 0.5, 0.0]))["status"] == "sticking_kinematics_candidate"
    assert classify_tendon_contact_kinematic_state(report([0.5, 0.5, 0.0]))["status"] == "sliding_kinematics_candidate"
    assert classify_tendon_contact_kinematic_state(report([0.3, 0.5, -0.0002]))["status"] == "geometric_penetration_candidate"


def test_contact_kinematic_state_rejects_invalid_report_and_tolerances():
    from app.ai.tendon_wrap_path import classify_tendon_contact_kinematic_state
    with pytest.raises(TendonWrapPathError, match="有效的相对接触"):
        classify_tendon_contact_kinematic_state({})
    report = {
        "status": "relative_contact_kinematics_candidate",
        "current_signed_normal_gap_m": 0.0,
        "tangential_relative_displacement_length_m": 0.0,
    }
    with pytest.raises(TendonWrapPathError, match="gap_tolerance"):
        classify_tendon_contact_kinematic_state(report, gap_tolerance_m=0)
    report["tangential_relative_displacement_length_m"] = float("nan")
    with pytest.raises(TendonWrapPathError, match="tangential_relative"):
        classify_tendon_contact_kinematic_state(report)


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


def test_complete_tendon_path_chain_combines_free_segments_and_continuous_surface_route():
    from app.ai.tendon_wrap_path import build_tendon_path_chain_candidate
    bvh = triangle_bvh()
    report = build_tendon_path_chain_candidate(
        [0.2, 0.2, 1], [0.6, 0.2, 1], bvh,
    )
    assert report["status"] == "generated_tendon_path_chain_candidate"
    selected = report["selected_candidate"]
    assert selected["status"] == "continuous_surface_with_free_segments_candidate"
    assert selected["path_points_m"][0] == pytest.approx([0.2, 0.2, 1])
    assert selected["path_points_m"][-1] == pytest.approx([0.6, 0.2, 1])
    assert selected["surface_path_points_m"][0] == pytest.approx([0.2, 0.2, 0])
    assert selected["surface_path_points_m"][-1] == pytest.approx([0.6, 0.2, 0])
    assert selected["free_segment_count"] == 2
    assert selected["path_length_m"] == pytest.approx(2.4, abs=1e-7)
    assert report["search_complete"] is True


def test_complete_tendon_path_chain_rejects_free_segment_that_does_not_first_contact_surface():
    from app.ai.tendon_wrap_path import build_tendon_path_chain_candidate
    with pytest.raises(TendonWrapPathError, match="首次接触"):
        build_tendon_path_chain_candidate(
            [0.2, 0.2, -1], [0.6, 0.2, -1], triangle_bvh(),
        )

