"""封闭三角网格的组合拓扑审计。

本模块只检查边/顶点邻域、面绕序与分量有向体积；不检测自交，
因此即使拓扑通过，也不能单独授权实体内外侧分类或无穿透证明。
"""
from __future__ import annotations

import math
from collections import defaultdict, deque

from app.ai.surface_collision import SurfaceGeometryError, TriangleMeshSurface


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
