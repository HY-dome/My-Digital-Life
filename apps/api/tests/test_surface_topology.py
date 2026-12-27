import pytest

from app.ai.surface_collision import build_triangle_mesh_surface
from app.ai.surface_topology import audit_closed_oriented_manifold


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
    # 两个闭合四面体仅共享一个顶点；该顶点的链接由两个不相连的环组成。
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
