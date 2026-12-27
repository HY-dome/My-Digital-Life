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
    assert report["status"] == "sandbox_geometric_audit"
    assert any("连续最小距离" in item for item in report["limitations"])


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
