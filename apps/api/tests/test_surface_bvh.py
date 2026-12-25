import pytest

from app.ai.surface_bvh import (
    build_triangle_mesh_bvh,
    closest_point_on_bvh,
    segment_bvh_intersection,
    refit_triangle_mesh_bvh,
    measure_bvh_quality,
    should_rebuild_bvh,
)
from app.ai.surface_collision import (
    SurfaceGeometryError,
    build_triangle_mesh_surface,
    closest_point_on_surface,
    segment_surface_intersection,
)


def multi_triangle_surface():
    vertices = []
    faces = []
    for z in range(12):
        base = len(vertices)
        vertices.extend([[0, 0, z], [1, 0, z], [0, 1, z]])
        faces.append([base, base + 1, base + 2])
    return build_triangle_mesh_surface(vertices, faces)


def test_bvh_closest_point_matches_brute_force_for_multiple_spatial_layers():
    surface = multi_triangle_surface()
    bvh = build_triangle_mesh_bvh(surface, leaf_size=2)
    for point in ([0.2, 0.2, 2.4], [0.5, -1, 8.1], [4, 4, 20]):
        actual = closest_point_on_bvh(bvh, point)
        expected = closest_point_on_surface(surface, point)
        assert actual["face_index"] == expected["face_index"]
        assert actual["point_m"] == pytest.approx(expected["point_m"])
        assert actual["distance_m"] == pytest.approx(expected["distance_m"])
        assert actual["barycentric"] == pytest.approx(expected["barycentric"])
        assert actual["normal_xyz"] == pytest.approx(expected["normal_xyz"])


def test_bvh_segment_query_matches_brute_force_first_hit():
    surface = multi_triangle_surface()
    bvh = build_triangle_mesh_bvh(surface, leaf_size=2)
    expected = segment_surface_intersection(surface, [0.2, 0.2, 20], [0.2, 0.2, -1])
    actual = segment_bvh_intersection(bvh, [0.2, 0.2, 20], [0.2, 0.2, -1])
    assert actual["face_index"] == expected["face_index"]
    assert actual["fraction"] == pytest.approx(expected["fraction"])
    assert actual["point_m"] == pytest.approx(expected["point_m"])


def test_bvh_returns_none_when_segment_misses_all_node_bounds():
    bvh = build_triangle_mesh_bvh(multi_triangle_surface())
    assert segment_bvh_intersection(bvh, [3, 3, 20], [3, 3, -1]) is None


def test_bvh_rejects_invalid_leaf_size_and_non_finite_query():
    surface = multi_triangle_surface()
    with pytest.raises(SurfaceGeometryError, match="leaf_size"):
        build_triangle_mesh_bvh(surface, leaf_size=0)
    bvh = build_triangle_mesh_bvh(surface)
    with pytest.raises(SurfaceGeometryError, match="finite"):
        closest_point_on_bvh(bvh, [0, float("nan"), 0])
    with pytest.raises(SurfaceGeometryError, match="finite"):
        closest_point_on_bvh(bvh, [0, 10**1000, 0])
    with pytest.raises(SurfaceGeometryError, match="finite"):
        segment_bvh_intersection(bvh, [0, 0, 0], [0, 10**1000, 1])



def test_bvh_refit_tracks_vertex_deformation_without_changing_topology():
    original = multi_triangle_surface()
    bvh = build_triangle_mesh_bvh(original, leaf_size=2)
    moved_vertices = [list(vertex) for vertex in original.vertices_m]
    moved_vertices[0][2] = 30
    deformed = build_triangle_mesh_surface(moved_vertices, [list(face) for face in original.triangles])
    refitted = refit_triangle_mesh_bvh(bvh, deformed)
    point = [0.1, 0.1, 29]
    actual = closest_point_on_bvh(refitted, point)
    expected = closest_point_on_surface(deformed, point)
    assert actual["face_index"] == expected["face_index"]
    assert actual["point_m"] == pytest.approx(expected["point_m"])
    assert actual["distance_m"] == pytest.approx(expected["distance_m"])

    segment_start = [0.1, 0.1, 40]
    segment_end = [0.1, 0.1, -1]
    expected_hit = segment_surface_intersection(deformed, segment_start, segment_end)
    actual_hit = segment_bvh_intersection(refitted, segment_start, segment_end)
    assert expected_hit is not None
    assert actual_hit is not None
    assert actual_hit["face_index"] == expected_hit["face_index"]
    assert actual_hit["fraction"] == pytest.approx(expected_hit["fraction"])
    assert actual_hit["point_m"] == pytest.approx(expected_hit["point_m"])


def test_bvh_refit_rejects_topology_changes():
    original = multi_triangle_surface()
    bvh = build_triangle_mesh_bvh(original)
    changed = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [[0, 1, 3]],
    )
    with pytest.raises(SurfaceGeometryError, match="topology"):
        refit_triangle_mesh_bvh(bvh, changed)


def overlapping_triangle_surface():
    return build_triangle_mesh_surface(
        [
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
        ],
        [[0, 1, 2], [3, 4, 5]],
    )


def test_bvh_tie_breaking_matches_brute_force_face_order():
    surface = overlapping_triangle_surface()
    bvh = build_triangle_mesh_bvh(surface, leaf_size=1)
    expected_closest = closest_point_on_surface(surface, [0.2, 0.2, 2])
    actual_closest = closest_point_on_bvh(bvh, [0.2, 0.2, 2])
    assert actual_closest["face_index"] == expected_closest["face_index"] == 0

    expected_hit = segment_surface_intersection(surface, [0.2, 0.2, 1], [0.2, 0.2, -1])
    actual_hit = segment_bvh_intersection(bvh, [0.2, 0.2, 1], [0.2, 0.2, -1])
    assert actual_hit["face_index"] == expected_hit["face_index"] == 0


def test_bvh_cannot_be_constructed_without_validated_builder():
    surface = multi_triangle_surface()
    from app.ai.surface_bvh import TriangleMeshBVH
    with pytest.raises(TypeError):
        TriangleMeshBVH(surface, None, 8)


def test_bvh_segment_bounds_preserve_narrow_phase_edge_tolerance():
    surface = build_triangle_mesh_surface(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
        [[0, 1, 2]],
    )
    bvh = build_triangle_mesh_bvh(surface, leaf_size=1)
    start = [-5e-11, 0.2, 1]
    end = [-5e-11, 0.2, -1]
    expected = segment_surface_intersection(surface, start, end)
    actual = segment_bvh_intersection(bvh, start, end)
    assert expected is not None
    assert actual is not None
    assert actual["face_index"] == expected["face_index"] == 0
    assert actual["fraction"] == pytest.approx(expected["fraction"])


def randomized_triangle_surface(seed=7319, face_count=72):
    import random

    rng = random.Random(seed)
    vertices = []
    faces = []
    for _ in range(face_count):
        x, y, z = (rng.uniform(-4.0, 4.0) for _ in range(3))
        width = rng.uniform(0.1, 1.2)
        height = rng.uniform(0.1, 1.2)
        base = len(vertices)
        vertices.extend([
            [x, y, z],
            [x + width, y, z],
            [x, y + height, z],
        ])
        faces.append([base, base + 1, base + 2])
    return build_triangle_mesh_surface(vertices, faces)


def assert_bvh_queries_match_brute_force(surface, seed, bvh=None):
    import random

    rng = random.Random(seed)
    if bvh is None:
        bvh = build_triangle_mesh_bvh(surface, leaf_size=3)
    for _ in range(40):
        point = [rng.uniform(-6.0, 6.0) for _ in range(3)]
        actual = closest_point_on_bvh(bvh, point)
        expected = closest_point_on_surface(surface, point)
        assert actual["face_index"] == expected["face_index"]
        assert actual["point_m"] == pytest.approx(expected["point_m"])
        assert actual["distance_m"] == pytest.approx(expected["distance_m"])
        assert actual["barycentric"] == pytest.approx(expected["barycentric"])

        start = [rng.uniform(-6.0, 6.0) for _ in range(3)]
        end = [rng.uniform(-6.0, 6.0) for _ in range(3)]
        expected_hit = segment_surface_intersection(surface, start, end)
        actual_hit = segment_bvh_intersection(bvh, start, end)
        assert (actual_hit is None) == (expected_hit is None)
        if expected_hit is not None:
            assert actual_hit["face_index"] == expected_hit["face_index"]
            assert actual_hit["fraction"] == pytest.approx(expected_hit["fraction"])
            assert actual_hit["point_m"] == pytest.approx(expected_hit["point_m"])


def test_bvh_randomized_queries_match_brute_force_before_and_after_refit():
    original = randomized_triangle_surface()
    assert_bvh_queries_match_brute_force(original, seed=991)

    moved_vertices = [
        [x + 0.15 * (index % 3), y - 0.08 * (index % 5), z + 0.12 * (index % 7)]
        for index, (x, y, z) in enumerate(original.vertices_m)
    ]
    deformed = build_triangle_mesh_surface(
        moved_vertices,
        [list(face) for face in original.triangles],
    )
    refitted = refit_triangle_mesh_bvh(
        build_triangle_mesh_bvh(original, leaf_size=3),
        deformed,
    )
    assert_bvh_queries_match_brute_force(deformed, seed=1991, bvh=refitted)


def test_bvh_quality_baseline_is_stable_and_refit_preserves_original_baseline():
    original = randomized_triangle_surface(seed=41, face_count=24)
    bvh = build_triangle_mesh_bvh(original, leaf_size=2)
    initial = measure_bvh_quality(bvh)
    assert initial["quality_ratio"] == pytest.approx(1.0)
    assert initial["current_quality"] == pytest.approx(initial["baseline_quality"])
    assert should_rebuild_bvh(bvh) is False

    moved_vertices = [
        [x + 0.03 * (index % 4), y - 0.02 * (index % 3), z + 0.01 * (index % 5)]
        for index, (x, y, z) in enumerate(original.vertices_m)
    ]
    deformed = build_triangle_mesh_surface(
        moved_vertices,
        [list(face) for face in original.triangles],
    )
    refitted = refit_triangle_mesh_bvh(bvh, deformed)
    quality = measure_bvh_quality(refitted)
    assert quality["baseline_quality"] == pytest.approx(initial["baseline_quality"])
    assert quality["quality_ratio"] > 0.0
    assert should_rebuild_bvh(refitted, max_quality_ratio=10**6) is False


def test_bvh_rebuild_recommendation_threshold_validation():
    bvh = build_triangle_mesh_bvh(multi_triangle_surface())
    with pytest.raises(SurfaceGeometryError, match="greater than 1"):
        should_rebuild_bvh(bvh, max_quality_ratio=1.0)
    with pytest.raises(SurfaceGeometryError, match="greater than 1"):
        should_rebuild_bvh(bvh, max_quality_ratio=float("nan"))
    with pytest.raises(SurfaceGeometryError, match="greater than 1"):
        should_rebuild_bvh(bvh, max_quality_ratio=10**1000)
