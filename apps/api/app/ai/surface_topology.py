"""封闭三角网格的组合拓扑审计。

本模块只检查边/顶点邻域、面绕序与分量有向体积；不检测自交，
因此即使拓扑通过，也不能单独授权实体内外侧分类或无穿透证明。
"""
from __future__ import annotations

import math
from collections import defaultdict, deque

from app.ai.surface_collision import SurfaceGeometryError, TriangleMeshSurface
from app.ai.triangle_pair_intersection import classify_triangle_pair


def audit_closed_oriented_manifold(surface: TriangleMeshSurface) -> dict:
    """审计边流形、顶点链接、面绕序和各连通分量的有向体积。

    接受多个彼此独立的封闭分量。全局向内或向外绕序均可通过；
    本函数不推断哪一侧是人体/骨骼实体，也不检测分量间或分量内部自交。
    """
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")

    edge_faces = defaultdict(list)
    vertex_links = defaultdict(list)
    for face_index, (a, b, c) in enumerate(surface.triangles):
        directed_edges = ((a, b), (b, c), (c, a))
        for start, end in directed_edges:
            edge_faces[tuple(sorted((start, end)))].append((face_index, start, end))
        vertex_links[a].append((b, c))
        vertex_links[b].append((c, a))
        vertex_links[c].append((a, b))

    boundary_edges = []
    nonmanifold_edges = []
    winding_conflicts = []
    face_adjacency = [set() for _ in surface.triangles]
    for edge, uses in edge_faces.items():
        if len(uses) == 1:
            boundary_edges.append(edge)
        elif len(uses) != 2:
            nonmanifold_edges.append({"edge": list(edge), "face_count": len(uses)})
        else:
            first, second = uses
            face_adjacency[first[0]].add(second[0])
            face_adjacency[second[0]].add(first[0])
            if first[1] == second[1] and first[2] == second[2]:
                winding_conflicts.append(edge)

    nonmanifold_vertices = []
    for vertex, link_edges in vertex_links.items():
        adjacency = defaultdict(set)
        for left, right in link_edges:
            adjacency[left].add(right)
            adjacency[right].add(left)
        if not adjacency or any(len(neighbors) != 2 for neighbors in adjacency.values()):
            nonmanifold_vertices.append(vertex)
            continue
        start = next(iter(adjacency))
        visited = {start}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        if len(visited) != len(adjacency):
            nonmanifold_vertices.append(vertex)

    components = []
    unseen = set(range(len(surface.triangles)))
    while unseen:
        seed = min(unseen)
        unseen.remove(seed)
        queue = deque([seed])
        component = []
        while queue:
            current = queue.popleft()
            component.append(current)
            for neighbor in face_adjacency[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        components.append(sorted(component))

    component_volumes = []
    zero_volume_components = []
    for component_index, face_indices in enumerate(components):
        reference_vertex_index = surface.triangles[face_indices[0]][0]
        reference = surface.vertices_m[reference_vertex_index]
        volume = 0.0
        component_vertices = set()
        for face_index in face_indices:
            a_index, b_index, c_index = surface.triangles[face_index]
            component_vertices.update((a_index, b_index, c_index))
            a, b, c = (surface.vertices_m[index] for index in (a_index, b_index, c_index))
            ar = tuple(a[axis] - reference[axis] for axis in range(3))
            br = tuple(b[axis] - reference[axis] for axis in range(3))
            cr = tuple(c[axis] - reference[axis] for axis in range(3))
            cross = (
                br[1] * cr[2] - br[2] * cr[1],
                br[2] * cr[0] - br[0] * cr[2],
                br[0] * cr[1] - br[1] * cr[0],
            )
            volume += sum(ar[axis] * cross[axis] for axis in range(3)) / 6.0
        coordinates = [surface.vertices_m[index] for index in component_vertices]
        extents = [
            max(point[axis] for point in coordinates) - min(point[axis] for point in coordinates)
            for axis in range(3)
        ]
        scale = max(extents)
        tolerance = max(scale ** 3 * 1e-12, 1e-18)
        if not math.isfinite(volume) or abs(volume) <= tolerance:
            zero_volume_components.append(component_index)
        component_volumes.append({
            "component_index": component_index,
            "face_count": len(face_indices),
            "vertex_count": len(component_vertices),
            "signed_volume_m3": volume,
        })

    closed = not boundary_edges and not nonmanifold_edges
    edge_manifold = not nonmanifold_edges
    vertex_manifold = not nonmanifold_vertices
    consistently_oriented = not winding_conflicts
    nonzero_component_volumes = not zero_volume_components
    passed = (
        closed
        and edge_manifold
        and vertex_manifold
        and consistently_oriented
        and nonzero_component_volumes
    )

    if nonmanifold_edges:
        status = "non_manifold_edges"
    elif boundary_edges:
        status = "open_surface"
    elif nonmanifold_vertices:
        status = "non_manifold_vertices"
    elif winding_conflicts:
        status = "inconsistent_winding"
    elif zero_volume_components:
        status = "zero_signed_volume_component"
    else:
        status = "closed_oriented_manifold"

    return {
        "status": status,
        "passes_closed_oriented_manifold_check": passed,
        "edge_count": len(edge_faces),
        "boundary_edge_count": len(boundary_edges),
        "boundary_edges": [list(edge) for edge in boundary_edges],
        "non_manifold_edge_count": len(nonmanifold_edges),
        "non_manifold_edges": nonmanifold_edges,
        "winding_conflict_count": len(winding_conflicts),
        "winding_conflict_edges": [list(edge) for edge in winding_conflicts],
        "non_manifold_vertex_count": len(nonmanifold_vertices),
        "non_manifold_vertices": sorted(nonmanifold_vertices),
        "connected_component_count": len(components),
        "components": component_volumes,
        "zero_signed_volume_component_indices": zero_volume_components,
        "self_intersection_status": "not_evaluated",
        "solid_classification_status": "not_eligible_self_intersection_unchecked",
        "limitations": [
            "该检查验证组合拓扑和一致面绕序，不检测三角形之间的几何自交或重叠。",
            "通过本检查不证明网格是无自交的嵌入曲面，不证明哪一侧为实体内部，也不授权点内外分类。",
            "多个封闭连通分量分别报告；分量之间的相交关系尚未检查。",
        ],
    }


def audit_triangle_pair_intersections(
    surface: TriangleMeshSurface,
    *,
    max_pair_checks: int = 2_000_000,
    max_reported_pairs: int = 256,
) -> dict:
    """结合 AABB 候选筛查与三角形对窄相位，保守审计网格自交。

    非邻接面仅在 AABB 重叠时进入精确 SAT；共享顶点/边的邻接面
    进入公共特征解析。可解析的单顶点接触会被确认，额外交叉会被检出；
    退化或数值不稳定的公共特征仍返回 indeterminate。预算耗尽或候选截断绝不报告通过。
    """
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    for name, value, minimum, maximum in (
        ("max_pair_checks", max_pair_checks, 1, 20_000_000),
        ("max_reported_pairs", max_reported_pairs, 1, 10_000),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise SurfaceGeometryError(f"{name} must be an integer from {minimum} to {maximum}")

    screen = screen_nonincident_triangle_aabb_overlaps(
        surface,
        max_pair_checks=max_pair_checks,
        max_reported_pairs=max_reported_pairs,
    )
    if screen["status"] == "indeterminate_pair_check_budget_exhausted" or screen["candidate_pairs_truncated"]:
        return {
            "status": "indeterminate",
            "reason": "aabb_screen_incomplete_or_candidate_report_truncated",
            "screen": screen,
            "pair_checks": 0,
            "self_intersection_status": "indeterminate",
            "solid_classification_status": "not_eligible_self_intersection_unresolved",
        }

    incident_pairs = set()
    vertex_faces = defaultdict(list)
    for face_index, face in enumerate(surface.triangles):
        for vertex_index in face:
            vertex_faces[vertex_index].append(face_index)
    for faces in vertex_faces.values():
        for offset, first_index in enumerate(faces):
            for second_index in faces[offset + 1:]:
                incident_pairs.add((first_index, second_index) if first_index < second_index else (second_index, first_index))
                if len(incident_pairs) + len(screen["candidate_pairs"]) > max_pair_checks:
                    return {
                        "status": "indeterminate",
                        "reason": "triangle_pair_check_budget_exhausted",
                        "screen": screen,
                        "pair_checks": len(incident_pairs),
                        "self_intersection_status": "indeterminate",
                        "solid_classification_status": "not_eligible_self_intersection_unresolved",
                    }

    candidate_pairs = {
        tuple(item["face_indices"]) for item in screen["candidate_pairs"]
    }
    all_pairs = sorted(incident_pairs.union(candidate_pairs))
    if screen["pair_checks"] + len(all_pairs) > max_pair_checks:
        return {
            "status": "indeterminate",
            "reason": "triangle_pair_check_budget_exhausted",
            "screen": screen,
            "pair_checks": 0,
            "self_intersection_status": "indeterminate",
            "solid_classification_status": "not_eligible_self_intersection_unresolved",
        }

    intersecting_pairs = []
    unresolved_pairs = []
    resolved_incident_contacts = 0
    separated_pairs = 0
    for first_index, second_index in all_pairs:
        result = classify_triangle_pair(surface, first_index, second_index)
        shared_count = result.get("shared_vertex_count", 0)
        if result["status"] == "separated":
            separated_pairs += 1
            continue
        if shared_count:
            extra_overlap = result.get("shared_feature_extra_overlap")
            if extra_overlap is False:
                resolved_incident_contacts += 1
                continue
            if extra_overlap is True:
                intersecting_pairs.append({
                    "face_indices": [first_index, second_index],
                    "reason": result["reason"],
                    "shared_feature_resolution": result.get("shared_feature_resolution"),
                })
                continue
            unresolved_pairs.append({
                "face_indices": [first_index, second_index],
                "reason": result.get("reason", "shared_feature_unresolved"),
                "shared_feature_resolution": result.get("shared_feature_resolution"),
            })
            continue
        if result["status"] == "intersecting":
            intersecting_pairs.append({
                "face_indices": [first_index, second_index],
                "reason": result["reason"],
                "shared_feature_resolution": "not_applicable",
            })
        else:
            unresolved_pairs.append({
                "face_indices": [first_index, second_index],
                "reason": result["reason"],
                "shared_feature_resolution": "not_applicable",
            })

    if intersecting_pairs:
        status = "self_intersection_detected"
        self_intersection_status = "detected"
    elif unresolved_pairs:
        status = "indeterminate"
        self_intersection_status = "indeterminate"
    else:
        status = "no_intersections_detected_within_checked_scope"
        self_intersection_status = "not_detected_within_checked_scope"

    return {
        "status": status,
        "pair_checks": screen["pair_checks"] + len(all_pairs),
        "incident_pair_count": len(incident_pairs),
        "nonincident_aabb_candidate_count": len(candidate_pairs),
        "resolved_incident_contact_count": resolved_incident_contacts,
        "separated_pair_count": separated_pairs,
        "intersecting_pair_count": len(intersecting_pairs),
        "intersecting_pairs": intersecting_pairs[:max_reported_pairs],
        "unresolved_pair_count": len(unresolved_pairs),
        "unresolved_pairs": unresolved_pairs[:max_reported_pairs],
        "screen": screen,
        "self_intersection_status": self_intersection_status,
        "solid_classification_status": (
            "not_eligible_self_intersection_detected" if intersecting_pairs
            else "not_eligible_self_intersection_unresolved" if unresolved_pairs
            else "not_eligible_until_topology_and_orientation_are_also_validated"
        ),
        "limitations": [
            "该审计只覆盖 AABB 候选及共享顶点邻接面组合；结果不替代封闭流形拓扑审计。",
            "可解析的共享单顶点接触会计为已解决；重复面额外重叠会被检出，退化或数值不稳定情形仍为不确定。",
            "只有本函数与封闭定向流形审计均通过，才可继续研究实体内外分类；本函数本身不执行内外分类。",
        ],
    }



def screen_nonincident_triangle_aabb_overlaps(
    surface: TriangleMeshSurface,
    *,
    max_pair_checks: int = 2_000_000,
    max_reported_pairs: int = 256,
) -> dict:
    """保守筛查不共享顶点的三角面对是否存在 AABB 重叠。

    AABB 重叠只表示可能相交，不表示三角形实际相交。共享顶点的面
    对作为局部拓扑邻接跳过，因此本筛查不能证明完整网格无自交。
    即使筛查未发现候选，也不得据此进行实体内外分类。
    """
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    for name, value, minimum, maximum in (
        ("max_pair_checks", max_pair_checks, 1, 20_000_000),
        ("max_reported_pairs", max_reported_pairs, 1, 10_000),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise SurfaceGeometryError(f"{name} must be an integer from {minimum} to {maximum}")

    face_bounds = []
    for face_index, face in enumerate(surface.triangles):
        points = [surface.vertices_m[index] for index in face]
        minimum = tuple(min(point[axis] for point in points) for axis in range(3))
        maximum = tuple(max(point[axis] for point in points) for axis in range(3))
        face_bounds.append((minimum, maximum, face_index, frozenset(face)))

    ordered = sorted(face_bounds, key=lambda item: (item[0][0], item[2]))
    active = []
    candidate_pairs = []
    incident_pairs_skipped = 0
    candidate_pairs_truncated = False
    pair_checks = 0
    budget_exhausted = False

    for current in ordered:
        current_min, current_max, current_index, current_vertices = current
        active = [item for item in active if item[1][0] >= current_min[0]]
        for other in active:
            if pair_checks >= max_pair_checks:
                budget_exhausted = True
                break
            pair_checks += 1
            other_min, other_max, other_index, other_vertices = other
            if len(current_vertices.intersection(other_vertices)) > 0:
                incident_pairs_skipped += 1
                continue
            overlaps = all(
                current_min[axis] <= other_max[axis]
                and other_min[axis] <= current_max[axis]
                for axis in (1, 2)
            )
            if overlaps:
                if len(candidate_pairs) < max_reported_pairs:
                    candidate_pairs.append({
                        "face_indices": sorted((other_index, current_index)),
                        "classification": "aabb_overlap_candidate_only",
                    })
                else:
                    candidate_pairs_truncated = True
        if budget_exhausted:
            break
        active.append(current)

    if budget_exhausted:
        status = "indeterminate_pair_check_budget_exhausted"
    elif candidate_pairs:
        status = "potential_nonincident_overlap"
    else:
        status = "no_nonincident_aabb_overlap"

    return {
        "status": status,
        "pair_checks": pair_checks,
        "max_pair_checks": max_pair_checks,
        "incident_face_pairs_skipped": incident_pairs_skipped,
        "candidate_pair_count_reported": len(candidate_pairs),
        "candidate_pairs_truncated": candidate_pairs_truncated,
        "candidate_pairs": candidate_pairs,
        "self_intersection_status": "not_proven_by_aabb_screen",
        "solid_classification_status": "not_eligible_full_self_intersection_test_missing",
        "limitations": [
            "AABB 重叠仅表示可能相交，必须进一步执行三角形精确相交测试。",
            "共享至少一个顶点的三角面对被跳过；其局部几何重叠尚未检查。",
            "未发现候选不等于网格无自交；该筛查不能授权实体内外分类或无穿透结论。",
            "达到比较预算时结果为不确定，不得将未完成筛查解释为通过。",
        ],
    }


def _validate_point_classifier(surface, boundary_tolerance_m: float) -> None:
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    if (
        isinstance(boundary_tolerance_m, bool)
        or not isinstance(boundary_tolerance_m, (int, float))
        or not math.isfinite(boundary_tolerance_m)
        or not 0.0 <= boundary_tolerance_m <= 1e-2
    ):
        raise SurfaceGeometryError("boundary_tolerance_m must be finite and between 0 and 1e-2")


def _audit_surface_for_point_classification(surface, max_pair_checks: int):
    topology = audit_closed_oriented_manifold(surface)
    if not topology["passes_closed_oriented_manifold_check"]:
        return topology, None, "closed_oriented_manifold_audit_failed"
    intersections = audit_triangle_pair_intersections(
        surface, max_pair_checks=max_pair_checks
    )
    if intersections["status"] != "no_intersections_detected_within_checked_scope":
        return topology, intersections, "self_intersection_audit_not_passed"
    return topology, intersections, None


def classify_point_against_surface_components(
    surface: TriangleMeshSurface,
    point_m,
    *,
    boundary_tolerance_m: float = 1e-8,
    max_pair_checks: int = 2_000_000,
) -> dict:
    """在拓扑与自交审计通过后，按连通分量计算点的广义绕数。"""
    _validate_point_classifier(surface, boundary_tolerance_m)
    topology, intersections, reason = _audit_surface_for_point_classification(
        surface, max_pair_checks
    )
    if reason == "closed_oriented_manifold_audit_failed":
        return {
            "status": "ineligible",
            "classification": "indeterminate",
            "reason": reason,
            "topology_audit": topology,
            "component_results": [],
        }
    if reason:
        return {
            "status": "ineligible",
            "classification": "indeterminate",
            "reason": reason,
            "topology_audit": topology,
            "intersection_audit": intersections,
            "component_results": [],
        }
    return _classify_point_against_surface_components_with_audits(
        surface,
        point_m,
        boundary_tolerance_m=boundary_tolerance_m,
        topology=topology,
        intersections=intersections,
        components=_surface_face_components(surface),
    )


def classify_points_against_surface_components(
    surface: TriangleMeshSurface,
    points_m,
    *,
    boundary_tolerance_m: float = 1e-8,
    max_pair_checks: int = 2_000_000,
) -> dict:
    """对多个点复用一次网格拓扑与自交预审计，逐点计算广义绕数。"""
    _validate_point_classifier(surface, boundary_tolerance_m)
    if not isinstance(points_m, (list, tuple)) or not 1 <= len(points_m) <= 34:
        raise SurfaceGeometryError("points_m must contain 1 to 34 points")
    topology, intersections, reason = _audit_surface_for_point_classification(
        surface, max_pair_checks
    )
    if reason:
        ineligible_results = [
            {
                "status": "ineligible",
                "classification": "indeterminate",
                "reason": reason,
                "topology_audit": topology,
                "intersection_audit": intersections,
                "component_results": [],
            }
            for _ in points_m
        ]
        return {
            "status": "ineligible",
            "reason": reason,
            "point_results": ineligible_results,
            "topology_audit": topology,
            "intersection_audit": intersections,
            "audit_reused_for_all_points": True,
        }

    components = _surface_face_components(surface)
    results = [
        _classify_point_against_surface_components_with_audits(
            surface,
            point,
            boundary_tolerance_m=boundary_tolerance_m,
            topology=topology,
            intersections=intersections,
            components=components,
        )
        for point in points_m
    ]
    return {
        "status": "classified" if all(
            item["status"] in ("classified_per_component", "boundary")
            for item in results
        ) else "indeterminate",
        "point_results": results,
        "topology_audit": {
            "status": topology["status"],
            "passes_closed_oriented_manifold_check": True,
        },
        "intersection_audit": {
            "status": intersections["status"],
            "self_intersection_status": intersections["self_intersection_status"],
        },
        "audit_reused_for_all_points": True,
    }


def _surface_face_components(surface: TriangleMeshSurface) -> list[list[int]]:
    """按共享边计算面连通分量；供批量点分类复用。"""
    edge_faces = defaultdict(list)
    for face_index, (a, b, c) in enumerate(surface.triangles):
        for left, right in ((a, b), (b, c), (c, a)):
            edge_faces[tuple(sorted((left, right)))].append(face_index)
    adjacency = [set() for _ in surface.triangles]
    for uses in edge_faces.values():
        if len(uses) == 2:
            first, second = uses
            adjacency[first].add(second)
            adjacency[second].add(first)
    components = []
    unseen = set(range(len(surface.triangles)))
    while unseen:
        seed = min(unseen)
        unseen.remove(seed)
        queue = deque([seed])
        faces = []
        while queue:
            current = queue.popleft()
            faces.append(current)
            for neighbor in adjacency[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        components.append(sorted(faces))
    return components


def _classify_point_against_surface_components_with_audits(
    surface: TriangleMeshSurface,
    point_m,
    *,
    boundary_tolerance_m: float,
    topology: dict,
    intersections: dict,
    components: list[list[int]],
) -> dict:
    """使用同一网格预审计和连通分量结果完成单点绕数分类。"""
    from app.ai.surface_collision import closest_point_on_surface

    nearest = closest_point_on_surface(surface, point_m)
    if nearest["distance_m"] <= boundary_tolerance_m:
        return {
            "status": "boundary",
            "classification": "boundary",
            "boundary_distance_m": nearest["distance_m"],
            "nearest_face_index": nearest["face_index"],
            "component_results": [],
            "topology_audit": {
                "status": topology["status"],
                "passes_closed_oriented_manifold_check": True,
            },
            "intersection_audit": {
                "status": intersections["status"],
                "self_intersection_status": intersections["self_intersection_status"],
            },
            "limitations": [
                "仅在拓扑与自交审计通过后，才报告边界分类。",
                "边界容差内的点不分类为内部或外部。",
                "实体分类按连通分量分别输出，不推断分量并集或空腔语义。",
            ],
        }

    point = tuple(float(value) for value in point_m)
    component_results = []
    for component_index, face_indices in enumerate(components):
        solid_angle = 0.0
        for face_index in face_indices:
            face = surface.triangles[face_index]
            vectors = [
                tuple(surface.vertices_m[index][axis] - point[axis] for axis in range(3))
                for index in face
            ]
            lengths = [math.sqrt(sum(value * value for value in vector)) for vector in vectors]
            if min(lengths) <= boundary_tolerance_m:
                return {
                    "status": "boundary",
                    "classification": "boundary",
                    "boundary_distance_m": nearest["distance_m"],
                    "nearest_face_index": nearest["face_index"],
                    "component_results": [],
                }
            a, b, c = vectors
            cross_bc = (
                b[1] * c[2] - b[2] * c[1],
                b[2] * c[0] - b[0] * c[2],
                b[0] * c[1] - b[1] * c[0],
            )
            numerator = sum(a[axis] * cross_bc[axis] for axis in range(3))
            denominator = (
                lengths[0] * lengths[1] * lengths[2]
                + sum(a[axis] * b[axis] for axis in range(3)) * lengths[2]
                + sum(b[axis] * c[axis] for axis in range(3)) * lengths[0]
                + sum(c[axis] * a[axis] for axis in range(3)) * lengths[1]
            )
            solid_angle += 2.0 * math.atan2(numerator, denominator)

        winding_number = solid_angle / (4.0 * math.pi)
        magnitude = abs(winding_number)
        if magnitude >= 0.75:
            classification = "inside"
        elif magnitude <= 0.25:
            classification = "outside"
        else:
            classification = "indeterminate"
        component_results.append({
            "component_index": component_index,
            "face_count": len(face_indices),
            "signed_winding_number": winding_number,
            "classification": classification,
        })

    classifications = {item["classification"] for item in component_results}
    overall_status = "classified_per_component" if "indeterminate" not in classifications else "indeterminate"
    return {
        "status": overall_status,
        "classification": "per_component_only",
        "boundary_distance_m": nearest["distance_m"],
        "component_results": component_results,
        "topology_audit": {
            "status": topology["status"],
            "passes_closed_oriented_manifold_check": True,
        },
        "intersection_audit": {
            "status": intersections["status"],
            "self_intersection_status": intersections["self_intersection_status"],
        },
        "limitations": [
            "广义绕数按连通分量分别计算；不把多个分量自动合并为并集，也不推断嵌套分量的空腔语义。",
            "绕数绝对值不低于 0.75 判为内部、不高于 0.25 判为外部，中间区域保守返回不确定。",
            "结果依赖当前网格、浮点精度、边界容差和自交审计预算，不代表真实人体组织解剖正确。",
        ],
    }
    surface: TriangleMeshSurface,
    point_m,
    *,
    boundary_tolerance_m: float,
    topology: dict,
    intersections: dict,
) -> dict:
    """使用同一网格预审计结果完成单点绕数分类。"""
    from app.ai.surface_collision import closest_point_on_surface

    nearest = closest_point_on_surface(surface, point_m)
    if nearest["distance_m"] <= boundary_tolerance_m:
        return {
            "status": "boundary",
            "classification": "boundary",
            "boundary_distance_m": nearest["distance_m"],
            "nearest_face_index": nearest["face_index"],
            "component_results": [],
            "topology_audit": {
                "status": topology["status"],
                "passes_closed_oriented_manifold_check": True,
            },
            "intersection_audit": {
                "status": intersections["status"],
                "self_intersection_status": intersections["self_intersection_status"],
            },
            "limitations": [
                "仅在拓扑与自交审计通过后，才报告边界分类。",
                "边界容差内的点不分类为内部或外部。",
                "实体分类按连通分量分别输出，不推断分量并集或空腔语义。",
            ],
        }

    # 以共享边建立连通分量，与拓扑审计采用相同的面邻接定义。
    edge_faces = defaultdict(list)
    for face_index, (a, b, c) in enumerate(surface.triangles):
        for left, right in ((a, b), (b, c), (c, a)):
            edge_faces[tuple(sorted((left, right)))].append(face_index)
    adjacency = [set() for _ in surface.triangles]
    for uses in edge_faces.values():
        if len(uses) == 2:
            first, second = uses
            adjacency[first].add(second)
            adjacency[second].add(first)

    components = []
    unseen = set(range(len(surface.triangles)))
    while unseen:
        seed = min(unseen)
        unseen.remove(seed)
        queue = deque([seed])
        faces = []
        while queue:
            current = queue.popleft()
            faces.append(current)
            for neighbor in adjacency[current]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        components.append(sorted(faces))

    point = tuple(float(value) for value in point_m)
    component_results = []
    for component_index, face_indices in enumerate(components):
        solid_angle = 0.0
        for face_index in face_indices:
            face = surface.triangles[face_index]
            vectors = [
                tuple(surface.vertices_m[index][axis] - point[axis] for axis in range(3))
                for index in face
            ]
            lengths = [math.sqrt(sum(value * value for value in vector)) for vector in vectors]
            if min(lengths) <= boundary_tolerance_m:
                return {
                    "status": "boundary",
                    "classification": "boundary",
                    "boundary_distance_m": nearest["distance_m"],
                    "nearest_face_index": nearest["face_index"],
                    "component_results": [],
                }
            a, b, c = vectors
            cross_bc = (
                b[1] * c[2] - b[2] * c[1],
                b[2] * c[0] - b[0] * c[2],
                b[0] * c[1] - b[1] * c[0],
            )
            numerator = sum(a[axis] * cross_bc[axis] for axis in range(3))
            denominator = (
                lengths[0] * lengths[1] * lengths[2]
                + sum(a[axis] * b[axis] for axis in range(3)) * lengths[2]
                + sum(b[axis] * c[axis] for axis in range(3)) * lengths[0]
                + sum(c[axis] * a[axis] for axis in range(3)) * lengths[1]
            )
            solid_angle += 2.0 * math.atan2(numerator, denominator)

        winding_number = solid_angle / (4.0 * math.pi)
        magnitude = abs(winding_number)
        if magnitude >= 0.75:
            classification = "inside"
        elif magnitude <= 0.25:
            classification = "outside"
        else:
            classification = "indeterminate"
        component_results.append({
            "component_index": component_index,
            "face_count": len(face_indices),
            "signed_winding_number": winding_number,
            "classification": classification,
        })

    classifications = {item["classification"] for item in component_results}
    overall_status = "classified_per_component" if "indeterminate" not in classifications else "indeterminate"
    return {
        "status": overall_status,
        "classification": "per_component_only",
        "boundary_distance_m": nearest["distance_m"],
        "component_results": component_results,
        "topology_audit": {
            "status": topology["status"],
            "passes_closed_oriented_manifold_check": True,
        },
        "intersection_audit": {
            "status": intersections["status"],
            "self_intersection_status": intersections["self_intersection_status"],
        },
        "limitations": [
            "广义绕数按连通分量分别计算；不把多个分量自动合并为并集，也不推断嵌套分量的空腔语义。",
            "绕数绝对值不低于 0.75 判为内部、不高于 0.25 判为外部，中间区域保守返回不确定。",
            "结果依赖当前网格、浮点精度、边界容差和自交审计预算，不代表真实人体组织解剖正确。",
        ],
    }
