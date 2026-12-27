import pytest

from app.ai.surface_bvh import build_triangle_mesh_bvh
from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.muscle_path_surface_audit import (
    MusclePathSurfaceAuditError,
    audit_muscle_path_against_bone_surface,
)


def bone_bvh():
    surface = build_triangle_mesh_surface(
        [[-1, -1, 0], [2, -1, 0], [-1, 2, 0]],
        [[0, 1, 2]],
    )
    return build_triangle_mesh_bvh(surface)


def closed_tetrahedron_bvh():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[1, 2, 3], [0, 2, 1], [0, 1, 3], [0, 3, 2]],
    )
    return build_triangle_mesh_bvh(surface)


def test_path_segment_intersection_is_detected_even_when_endpoints_are_clear():
    report = audit_muscle_path_against_bone_surface(
        [[0.2, 0.2, 1], [0.2, 0.2, -1]],
        bone_bvh(),
        minimum_clearance_m=0.01,
        sample_spacing_m=0.25,
    )
    assert report["intersection_count"] == 1
    assert report["intersections"][0]["point_m"] == pytest.approx([0.2, 0.2, 0])
    assert report["passes_sampled_checks"] is False


def test_parallel_path_reports_sampled_clearance_violations():
    report = audit_muscle_path_against_bone_surface(
        [[0.1, 0.1, 0.02], [0.8, 0.1, 0.02]],
        bone_bvh(),
        minimum_clearance_m=0.05,
        sample_spacing_m=0.2,
    )
    assert report["intersection_count"] == 0
    assert report["minimum_sampled_distance_m"] == pytest.approx(0.02)
    assert report["below_clearance_sample_count"] == report["sample_count"]
    assert report["passes_sampled_checks"] is False


def test_closed_mesh_path_outside_every_component_passes_nonpenetration():
    report = audit_muscle_path_against_bone_surface(
        [[2, 2, 2], [3, 2, 2]],
        closed_tetrahedron_bvh(),
        minimum_clearance_m=0.01,
        sample_spacing_m=0.1,
    )
    assert report["intersection_count"] == 0
    assert report["surface_side_status"] == "proven_outside_all_checked_components"
    assert report["passes_nonpenetration_check"] is True
    assert len(report["path_point_classifications"]) == 2
    assert report["surface_audit_reused_for_path_points"] is True
    assert all(
        item["component_results"][0]["classification"] == "outside"
        for item in report["path_point_classifications"]
    )


def test_closed_mesh_path_with_inside_control_point_fails_nonpenetration():
    report = audit_muscle_path_against_bone_surface(
        [[0.1, 0.1, 0.1], [0.2, 0.1, 0.1]],
        closed_tetrahedron_bvh(),
        minimum_clearance_m=0.0,
        sample_spacing_m=0.05,
    )
    assert report["surface_side_status"] == "path_point_inside_bone_component"
    assert report["passes_nonpenetration_check"] is False


def test_closed_mesh_path_crossing_surface_fails_nonpenetration():
    report = audit_muscle_path_against_bone_surface(
        [[0.1, 0.1, 0.1], [2, 0.1, 0.1]],
        closed_tetrahedron_bvh(),
        minimum_clearance_m=0.0,
        sample_spacing_m=0.1,
    )
    assert report["intersection_count"] >= 1
    assert report["surface_side_status"] == "surface_intersection_or_boundary_contact"
    assert report["passes_nonpenetration_check"] is False


def test_path_outside_clearance_passes_sampled_checks():
    report = audit_muscle_path_against_bone_surface(
        [[0.1, 0.1, 0.1], [0.8, 0.1, 0.1]],
        bone_bvh(),
        minimum_clearance_m=0.05,
        sample_spacing_m=0.2,
    )
    assert report["intersection_count"] == 0
    assert report["below_clearance_sample_count"] == 0
    assert report["passes_sampled_checks"] is True
    assert report["continuous_clearance_status"] == "indeterminate"
    assert report["passes_continuous_clearance_check"] is False
    assert report["continuous_clearance_scope"] == "unsigned_distance_to_surface_only"
    assert report["surface_side_status"] == "ineligible_mesh_or_intersection_audit"
    assert report["passes_nonpenetration_check"] is False
    assert report["status"] == "sandbox_geometric_audit"
    assert any("连续间隙下界" in item for item in report["limitations"])



def test_dense_sampling_proves_conservative_continuous_clearance_lower_bound():
    report = audit_muscle_path_against_bone_surface(
        [[0.1, 0.1, 0.1], [0.8, 0.1, 0.1]],
        bone_bvh(),
        minimum_clearance_m=0.05,
        sample_spacing_m=0.05,
    )
    assert report["minimum_sampled_distance_m"] == pytest.approx(0.1)
    assert report["continuous_clearance_lower_bound_m"] == pytest.approx(0.075)
    assert report["continuous_clearance_status"] == "proven_clearance"
    assert report["passes_continuous_clearance_check"] is True
    assert report["surface_side_status"] == "ineligible_mesh_or_intersection_audit"
    assert report["passes_nonpenetration_check"] is False


def test_intersection_forces_continuous_clearance_failure():
    report = audit_muscle_path_against_bone_surface(
        [[0.2, 0.2, 1], [0.2, 0.2, -1]],
        bone_bvh(),
        minimum_clearance_m=0.01,
        sample_spacing_m=0.25,
    )
    assert report["continuous_clearance_status"] == "intersection_detected"
    assert report["continuous_clearance_lower_bound_m"] == 0
    assert report["passes_continuous_clearance_check"] is False

def test_path_sampling_respects_spacing_and_deduplicates_shared_vertices():
    report = audit_muscle_path_against_bone_surface(
        [[0.1, 0.1, 0.1], [0.5, 0.1, 0.1], [0.9, 0.1, 0.1]],
        bone_bvh(),
        minimum_clearance_m=0.01,
        sample_spacing_m=0.15,
    )
    assert report["sample_count"] == 7
    assert report["maximum_sample_spacing_m"] == pytest.approx(0.15)
    assert report["passes_sampled_checks"] is True


def test_path_audit_rejects_invalid_points_spacing_and_sample_budgets():
    bvh = bone_bvh()
    with pytest.raises(MusclePathSurfaceAuditError, match="2 to 34"):
        audit_muscle_path_against_bone_surface([[0, 0, 1]], bvh)
    with pytest.raises(MusclePathSurfaceAuditError, match="distinct"):
        audit_muscle_path_against_bone_surface([[0, 0, 1], [0, 0, 1]], bvh)
    with pytest.raises(MusclePathSurfaceAuditError, match="sample_spacing_m"):
        audit_muscle_path_against_bone_surface([[0, 0, 1], [1, 0, 1]], bvh, sample_spacing_m=0)
    with pytest.raises(MusclePathSurfaceAuditError, match="max_pair_checks"):
        audit_muscle_path_against_bone_surface(
            [[0, 0, 1], [1, 0, 1]], bvh, max_pair_checks=0
        )
    with pytest.raises(MusclePathSurfaceAuditError, match="20000 sample"):
        audit_muscle_path_against_bone_surface(
            [[0, 0, 1], [3, 0, 1]],
            bvh,
            sample_spacing_m=0.0001,
        )
    with pytest.raises(MusclePathSurfaceAuditError, match="1000 meter"):
        audit_muscle_path_against_bone_surface([[0, 0, 0], [1001, 0, 0]], bvh)
    with pytest.raises(MusclePathSurfaceAuditError, match="finite"):
        audit_muscle_path_against_bone_surface([[0, 0, 1], [float("nan"), 0, 0]], bvh)

def test_coplanar_path_crossing_triangle_is_reported_as_surface_contact():
    report = audit_muscle_path_against_bone_surface(
        [[-2.0, 0.25, 0], [0.75, 0.25, 0]],
        bone_bvh(),
        minimum_clearance_m=0.0,
        sample_spacing_m=0.1,
    )
    assert report["intersection_count"] == 1
    assert report["intersections"][0]["fraction"] == pytest.approx(4 / 11)
    assert report["surface_side_status"] == "surface_intersection_or_boundary_contact"
    assert report["passes_nonpenetration_check"] is False


def test_path_endpoint_touching_triangle_is_reported_as_surface_contact():
    report = audit_muscle_path_against_bone_surface(
        [[0.2, 0.2, 0], [0.2, 0.2, 1]],
        bone_bvh(),
        minimum_clearance_m=0.0,
        sample_spacing_m=0.1,
    )
    assert report["intersection_count"] == 1
    assert report["intersections"][0]["fraction"] == pytest.approx(0.0)
    assert report["surface_side_status"] == "surface_intersection_or_boundary_contact"
    assert report["passes_nonpenetration_check"] is False


def test_path_touching_triangle_edge_coplanarly_is_reported_as_contact():
    report = audit_muscle_path_against_bone_surface(
        [[-1.5, -1, 0], [0.5, -1, 0]],
        bone_bvh(),
        minimum_clearance_m=0.0,
        sample_spacing_m=0.1,
    )
    assert report["intersection_count"] == 1
    assert report["intersections"][0]["fraction"] == pytest.approx(0.25)
    assert report["surface_side_status"] == "surface_intersection_or_boundary_contact"
    assert report["passes_nonpenetration_check"] is False


def test_path_parallel_above_triangle_does_not_report_surface_intersection():
    report = audit_muscle_path_against_bone_surface(
        [[-0.5, 0.25, 1e-5], [0.75, 0.25, 1e-5]],
        bone_bvh(),
        minimum_clearance_m=0.0,
        sample_spacing_m=0.1,
    )
    assert report["intersection_count"] == 0
    assert report["surface_side_status"] == "ineligible_mesh_or_intersection_audit"
    assert report["passes_nonpenetration_check"] is False
