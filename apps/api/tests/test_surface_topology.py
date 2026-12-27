import pytest

from app.ai.surface_collision import (
    SurfaceGeometryError,
    build_triangle_mesh_surface,
)
from app.ai.surface_topology import (
    audit_closed_oriented_manifold,
    audit_triangle_pair_intersections,
    screen_nonincident_triangle_aabb_overlaps,
)


def tetrahedron():
    return build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
    )


def test_closed_oriented_tetrahedron_passes_combinatorial_topology_only():
    report = audit_closed_oriented_manifold(tetrahedron())
    assert report["status"] == "closed_oriented_manifold"
    assert report["passes_closed_oriented_manifold_check"] is True
    assert report["boundary_edge_count"] == 0
    assert report["non_manifold_edge_count"] == 0
    assert report["winding_conflict_count"] == 0
    assert report["non_manifold_vertex_count"] == 0
    assert report["connected_component_count"] == 1
    assert report["components"][0]["signed_volume_m3"] > 0
    assert report["self_intersection_status"] == "not_evaluated"
    assert report["solid_classification_status"] == "not_eligible_self_intersection_unchecked"


def test_reversed_global_winding_remains_consistent():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]],
    )
    report = audit_closed_oriented_manifold(surface)
    assert report["passes_closed_oriented_manifold_check"] is True
    assert report["components"][0]["signed_volume_m3"] < 0


def test_open_triangle_is_reported_as_open_surface():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )
    report = audit_closed_oriented_manifold(surface)
    assert report["status"] == "open_surface"
    assert report["passes_closed_oriented_manifold_check"] is False
    assert report["boundary_edge_count"] == 3


def test_three_faces_sharing_one_edge_are_non_manifold():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1]],
        [[0, 1, 2], [1, 0, 3], [0, 1, 4]],
    )
    report = audit_closed_oriented_manifold(surface)
    assert report["status"] == "non_manifold_edges"
    assert report["non_manifold_edge_count"] == 1
    assert report["passes_closed_oriented_manifold_check"] is False


def test_inconsistent_shared_edge_winding_is_rejected():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0]],
        [[0, 1, 2], [0, 1, 3]],
    )
    report = audit_closed_oriented_manifold(surface)
    assert report["winding_conflict_count"] == 1
    assert report["status"] == "open_surface"


def test_disconnected_vertex_fan_is_rejected_even_when_edges_are_not_overused():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
            [-1, 0, 0], [0, -1, 0], [0, 0, -1],
        ],
        [
            [0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3],
            [0, 5, 4], [0, 4, 6], [0, 6, 5], [4, 5, 6],
        ],
    )
    report = audit_closed_oriented_manifold(surface)
    assert report["non_manifold_vertex_count"] == 1
    assert report["passes_closed_oriented_manifold_check"] is False


def test_multiple_disjoint_closed_components_are_reported_individually():
    vertices = [
        [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
        [3, 0, 0], [4, 0, 0], [3, 1, 0], [3, 0, 1],
    ]
    faces = [
        [0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3],
        [4, 6, 5], [4, 5, 7], [4, 7, 6], [5, 6, 7],
    ]
    report = audit_closed_oriented_manifold(build_triangle_mesh_surface(vertices, faces))
    assert report["passes_closed_oriented_manifold_check"] is True
    assert report["connected_component_count"] == 2
    assert all(item["signed_volume_m3"] > 0 for item in report["components"])


def test_separated_nonincident_triangles_have_no_aabb_overlap_candidate():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [3, 0, 0], [4, 0, 0], [3, 1, 0],
        ],
        [[0, 1, 2], [3, 4, 5]],
    )
    report = screen_nonincident_triangle_aabb_overlaps(surface)
    assert report["status"] == "no_nonincident_aabb_overlap"
    assert report["candidate_pair_count_reported"] == 0
    assert report["self_intersection_status"] == "not_proven_by_aabb_screen"
    assert report["solid_classification_status"] == "not_eligible_full_self_intersection_test_missing"


def test_overlapping_aabbs_are_candidates_not_claimed_intersections():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [2, 0, 0], [0, 2, 0],
            [0.2, 0.2, -1], [0.2, 0.2, 1], [0.8, 0.8, 0],
        ],
        [[0, 1, 2], [3, 4, 5]],
    )
    report = screen_nonincident_triangle_aabb_overlaps(surface)
    assert report["status"] == "potential_nonincident_overlap"
    assert report["candidate_pair_count_reported"] == 1
    assert report["candidate_pairs"][0]["classification"] == "aabb_overlap_candidate_only"


def test_topologically_incident_face_pairs_are_counted_as_skipped():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 1, 3]],
    )
    report = screen_nonincident_triangle_aabb_overlaps(surface)
    assert report["incident_face_pairs_skipped"] == 1
    assert report["status"] == "no_nonincident_aabb_overlap"
    assert report["self_intersection_status"] == "not_proven_by_aabb_screen"


def test_pair_check_budget_exhaustion_is_indeterminate():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [0, 0, 1], [1, 0, 1], [0, 1, 1],
            [0, 0, 2], [1, 0, 2], [0, 1, 2],
        ],
        [[0, 1, 2], [3, 4, 5], [6, 7, 8]],
    )
    report = screen_nonincident_triangle_aabb_overlaps(surface, max_pair_checks=1)
    assert report["status"] == "indeterminate_pair_check_budget_exhausted"
    assert report["solid_classification_status"] == "not_eligible_full_self_intersection_test_missing"


def test_invalid_screen_budgets_are_rejected():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )
    with pytest.raises(SurfaceGeometryError, match="max_pair_checks"):
        screen_nonincident_triangle_aabb_overlaps(surface, max_pair_checks=True)



def test_candidate_report_truncation_only_true_when_an_extra_pair_exists():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
        ],
        [[0, 1, 2], [3, 4, 5], [6, 7, 8]],
    )
    exactly_three = screen_nonincident_triangle_aabb_overlaps(
        surface, max_reported_pairs=3
    )
    capped = screen_nonincident_triangle_aabb_overlaps(
        surface, max_reported_pairs=1
    )
    assert exactly_three["candidate_pair_count_reported"] == 3
    assert exactly_three["candidate_pairs_truncated"] is False
    assert capped["candidate_pair_count_reported"] == 1
    assert capped["candidate_pairs_truncated"] is True


def test_aabb_touching_boundary_is_retained_as_a_candidate():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [1, 0, 0], [2, 0, 0], [1, 1, 0],
        ],
        [[0, 1, 2], [3, 4, 5]],
    )
    report = screen_nonincident_triangle_aabb_overlaps(surface)
    assert report["candidate_pair_count_reported"] == 1
    assert report["candidate_pairs"][0]["classification"] == "aabb_overlap_candidate_only"



def test_triangle_pair_audit_resolves_tetrahedron_incident_edges():
    report = audit_triangle_pair_intersections(tetrahedron())
    assert report["status"] == "no_intersections_detected_within_checked_scope"
    assert report["resolved_incident_contact_count"] == 6
    assert report["unresolved_pair_count"] == 0
    assert report["self_intersection_status"] == "not_detected_within_checked_scope"


def test_triangle_pair_audit_detects_nonincident_crossing_faces():
    surface = build_triangle_mesh_surface(
        [
            [0, 0, 0], [2, 0, 0], [0, 2, 0],
            [0.5, 0.5, -1], [0.5, 0.5, 1], [1.5, 0.5, 0],
        ],
        [[0, 1, 2], [3, 4, 5]],
    )
    report = audit_triangle_pair_intersections(surface)
    assert report["status"] == "self_intersection_detected"
    assert report["intersecting_pair_count"] == 1
    assert report["self_intersection_status"] == "detected"


def test_triangle_pair_audit_resolves_disjoint_shared_vertex_contact():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]],
        [[0, 1, 2], [0, 3, 4]],
    )
    report = audit_triangle_pair_intersections(surface)
    assert report["status"] == "no_intersections_detected_within_checked_scope"
    assert report["resolved_incident_contact_count"] == 1
    assert report["unresolved_pair_count"] == 0
    assert report["self_intersection_status"] == "not_detected_within_checked_scope"


def test_triangle_pair_audit_combines_broad_and_narrow_phase_budget():
    report = audit_triangle_pair_intersections(tetrahedron(), max_pair_checks=1)
    assert report["status"] == "indeterminate"
    assert report["self_intersection_status"] == "indeterminate"



def test_point_classifier_uses_generalized_winding_for_tetrahedron():
    from app.ai.surface_topology import classify_point_against_surface_components

    surface = tetrahedron()
    inside = classify_point_against_surface_components(surface, [0.1, 0.1, 0.1])
    outside = classify_point_against_surface_components(surface, [2.0, 2.0, 2.0])
    assert inside["status"] == "classified_per_component"
    assert inside["component_results"][0]["classification"] == "inside"
    assert abs(inside["component_results"][0]["signed_winding_number"]) > 0.75
    assert outside["component_results"][0]["classification"] == "outside"


def test_point_classifier_returns_boundary_near_surface():
    from app.ai.surface_topology import classify_point_against_surface_components

    report = classify_point_against_surface_components(
        tetrahedron(), [0.2, 0.2, 0.0], boundary_tolerance_m=1e-8
    )
    assert report["status"] == "boundary"
    assert report["classification"] == "boundary"


def test_point_classifier_refuses_open_surface():
    from app.ai.surface_topology import classify_point_against_surface_components

    open_surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]
    )
    report = classify_point_against_surface_components(open_surface, [0.2, 0.2, 0.1])
    assert report["status"] == "ineligible"
    assert report["reason"] == "closed_oriented_manifold_audit_failed"

    # Even a point geometrically on an open surface is ineligible: boundary
    # is a classification result only after topology and self-intersection audits.
    boundary_report = classify_point_against_surface_components(
        open_surface, [0.2, 0.2, 0.0]
    )
    assert boundary_report["status"] == "ineligible"
    assert boundary_report["classification"] == "indeterminate"
    assert boundary_report["reason"] == "closed_oriented_manifold_audit_failed"


def test_point_classifier_reports_multiple_components_independently():
    from app.ai.surface_topology import classify_point_against_surface_components

    vertices = [
        [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
        [3, 0, 0], [4, 0, 0], [3, 1, 0], [3, 0, 1],
    ]
    faces = [
        [0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3],
        [4, 6, 5], [4, 5, 7], [4, 7, 6], [5, 6, 7],
    ]
    surface = build_triangle_mesh_surface(vertices, faces)
    report = classify_point_against_surface_components(surface, [0.1, 0.1, 0.1])
    assert report["status"] == "classified_per_component"
    assert [item["classification"] for item in report["component_results"]] == [
        "inside", "outside"
    ]


def test_point_classifier_handles_reversed_global_winding():
    from app.ai.surface_topology import classify_point_against_surface_components

    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]],
    )
    report = classify_point_against_surface_components(surface, [0.1, 0.1, 0.1])
    assert report["component_results"][0]["classification"] == "inside"
    assert report["component_results"][0]["signed_winding_number"] < -0.75



def test_batch_point_classifier_reuses_one_mesh_eligibility_audit(monkeypatch):
    import app.ai.surface_topology as topology_module

    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[1, 2, 3], [0, 2, 1], [0, 1, 3], [0, 3, 2]],
    )
    calls = {"topology": 0, "intersections": 0}
    original_topology = topology_module.audit_closed_oriented_manifold
    original_intersections = topology_module.audit_triangle_pair_intersections

    def count_topology(*args, **kwargs):
        calls["topology"] += 1
        return original_topology(*args, **kwargs)

    def count_intersections(*args, **kwargs):
        calls["intersections"] += 1
        return original_intersections(*args, **kwargs)

    monkeypatch.setattr(topology_module, "audit_closed_oriented_manifold", count_topology)
    monkeypatch.setattr(topology_module, "audit_triangle_pair_intersections", count_intersections)

    report = topology_module.classify_points_against_surface_components(
        surface,
        [[2, 2, 2], [0.1, 0.1, 0.1], [3, 2, 2]],
    )
    assert report["status"] == "classified"
    assert [item["component_results"][0]["classification"] for item in report["point_results"]] == [
        "outside", "inside", "outside"
    ]
    assert calls == {"topology": 1, "intersections": 1}


def test_batch_point_classifier_builds_face_components_once(monkeypatch):
    import app.ai.surface_topology as topology_module

    surface = tetrahedron()
    original = topology_module._surface_face_components
    calls = {"count": 0}

    def counted_components(mesh):
        calls["count"] += 1
        return original(mesh)

    monkeypatch.setattr(topology_module, "_surface_face_components", counted_components)
    report = topology_module.classify_points_against_surface_components(
        surface, [[2, 2, 2], [0.1, 0.1, 0.1], [3, 2, 2]]
    )
    assert report["status"] == "classified"
    assert calls["count"] == 1
