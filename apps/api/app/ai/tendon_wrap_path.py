"""基于三角网格边图生成肌腱绕骨候选路径。

这是离散几何候选，不是连续测地线、真实肌腱接触求解或解剖学验证。
"""
from __future__ import annotations

import heapq
import math

from app.ai.surface_bvh import closest_point_on_bvh, segment_bvh_intersection
from app.ai.surface_collision import SurfaceGeometryError, _vec3


class TendonWrapPathError(ValueError):
    """当肌腱绕行候选路径输入无效或无法构造时抛出。"""


def _distance(a, b):
    return math.sqrt(sum((a[axis] - b[axis]) ** 2 for axis in range(3)))


def _connector_reaches_projection(bvh, anchor, projection, tolerance):
    if _distance(anchor, projection) <= tolerance:
        return True
    hit = segment_bvh_intersection(bvh, anchor, projection)
    if hit is None:
        raise TendonWrapPathError("自由段未能验证到达其表面投影点")
    if hit["fraction"] < 1.0 - 1e-8:
        raise TendonWrapPathError("自由段在到达指定投影点前已接触网格表面")
    if _distance(hit["point_m"], projection) > tolerance:
        raise TendonWrapPathError("自由段首次表面接触与投影点不一致")
    return True


def build_tendon_wrap_candidate(
    start_anchor_m,
    end_anchor_m,
    bone_bvh,
    *,
    projection_tolerance_m=1e-7,
    maximum_mesh_vertices=200000,
):
    """通过端点最近投影和网格边图 Dijkstra 构造离散绕行候选。

    两端自由段必须在其投影点首次接触网格；中间路径沿网格边行进。
    该算法不搜索连续曲面上的最短测地线，也不求解圆滑接触切线。
    """
    from app.ai.surface_bvh import TriangleMeshBVH

    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise TendonWrapPathError("bone_bvh 必须是经过校验的 TriangleMeshBVH")
    if isinstance(maximum_mesh_vertices, bool) or not isinstance(maximum_mesh_vertices, int) or not 3 <= maximum_mesh_vertices <= 200000:
        raise TendonWrapPathError("maximum_mesh_vertices 必须在 3 到 200000 之间")
    if len(bone_bvh.surface.vertices_m) > maximum_mesh_vertices:
        raise TendonWrapPathError("网格顶点数超过绕行候选计算预算")
    if isinstance(projection_tolerance_m, bool) or not isinstance(projection_tolerance_m, (int, float)):
        raise TendonWrapPathError("projection_tolerance_m 必须是有限正数")
    tolerance = float(projection_tolerance_m)
    if not math.isfinite(tolerance) or not 1e-10 <= tolerance <= 1e-3:
        raise TendonWrapPathError("projection_tolerance_m 必须在 1e-10 到 1e-3 米之间")
    try:
        start = _vec3(start_anchor_m, "start_anchor_m")
        end = _vec3(end_anchor_m, "end_anchor_m")
    except SurfaceGeometryError as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if _distance(start, end) <= 1e-12:
        raise TendonWrapPathError("肌腱两端锚点必须不同")

    start_projection = closest_point_on_bvh(bone_bvh, start)
    end_projection = closest_point_on_bvh(bone_bvh, end)
    if start_projection is None or end_projection is None:
        raise TendonWrapPathError("骨骼网格没有可查询的表面")
    start_point = tuple(start_projection["point_m"])
    end_point = tuple(end_projection["point_m"])
    _connector_reaches_projection(bone_bvh, start, start_point, tolerance)
    _connector_reaches_projection(bone_bvh, end, end_point, tolerance)

    surface = bone_bvh.surface
    vertex_count = len(surface.vertices_m)
    adjacency = [[] for _ in range(vertex_count)]
    edge_set = set()
    for face in surface.triangles:
        for first, second in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            edge = (min(first, second), max(first, second))
            if edge in edge_set:
                continue
            edge_set.add(edge)
            weight = _distance(surface.vertices_m[edge[0]], surface.vertices_m[edge[1]])
            if not math.isfinite(weight) or weight <= 1e-12:
                raise TendonWrapPathError("网格边长度无效")
            adjacency[edge[0]].append((edge[1], weight))
            adjacency[edge[1]].append((edge[0], weight))

    start_face = surface.triangles[start_projection["face_index"]]
    end_face = surface.triangles[end_projection["face_index"]]
    distances = [math.inf] * vertex_count
    previous = [None] * vertex_count
    queue = []
    for vertex in sorted(start_face):
        cost = _distance(start_point, surface.vertices_m[vertex])
        if cost < distances[vertex]:
            distances[vertex] = cost
            heapq.heappush(queue, (cost, vertex))

    target_costs = {
        vertex: _distance(surface.vertices_m[vertex], end_point)
        for vertex in end_face
    }
    best_total = math.inf
    best_vertex = None
    while queue:
        cost, vertex = heapq.heappop(queue)
        if cost != distances[vertex] or cost >= best_total:
            continue
        if vertex in target_costs:
            total = cost + target_costs[vertex]
            if total < best_total or (total == best_total and (best_vertex is None or vertex < best_vertex)):
                best_total = total
                best_vertex = vertex
        for neighbor, weight in adjacency[vertex]:
            candidate = cost + weight
            if candidate < distances[neighbor]:
                distances[neighbor] = candidate
                previous[neighbor] = vertex
                heapq.heappush(queue, (candidate, neighbor))

    if best_vertex is None or not math.isfinite(best_total):
        raise TendonWrapPathError("两端投影点所在网格区域之间不存在边连通路径")
    route_vertices = []
    cursor = best_vertex
    while cursor is not None:
        route_vertices.append(cursor)
        cursor = previous[cursor]
    route_vertices.reverse()

    surface_points = [start_point]
    surface_points.extend(surface.vertices_m[index] for index in route_vertices)
    surface_points.append(end_point)
    compact_surface_points = []
    for point in surface_points:
        if not compact_surface_points or _distance(point, compact_surface_points[-1]) > tolerance:
            compact_surface_points.append(tuple(point))

    path = [start]
    if _distance(path[-1], start_point) > tolerance:
        path.append(start_point)
    for point in compact_surface_points[1:]:
        if _distance(path[-1], point) > tolerance:
            path.append(point)
    if _distance(path[-1], end) > tolerance:
        path.append(end)
    if len(path) < 2:
        raise TendonWrapPathError("绕行候选路径退化为零长度")

    path_length = sum(_distance(path[index], path[index + 1]) for index in range(len(path) - 1))
    if not math.isfinite(path_length):
        raise TendonWrapPathError("绕行候选路径长度不是有限值")
    return {
        "status": "discrete_mesh_edge_candidate",
        "path_points_m": [list(point) for point in path],
        "surface_contact_start_m": list(start_point),
        "surface_contact_end_m": list(end_point),
        "start_face_index": start_projection["face_index"],
        "end_face_index": end_projection["face_index"],
        "surface_route_vertex_indices": route_vertices,
        "path_length_m": path_length,
        "surface_route_length_m": best_total,
        "free_segment_count": int(_distance(start, start_point) > tolerance) + int(_distance(end, end_point) > tolerance),
        "surface_edge_segment_count": max(0, len(compact_surface_points) - 1),
        "limitations": [
            "表面路径仅沿三角网格边图行进，是离散候选，不是连续曲面测地线。",
            "未求解接触切线、光滑曲率、摩擦、张力平衡、肌腱横截面或组织变形。",
            "最近点投影仅用于生成候选接触点，不代表真实解剖学包裹点。",
            "端点自由段只检查其到投影点的首次表面接触；未证明整个肌腱实体的连续无穿透。",
            "网格必须来自独立验证的米制骨骼资产；本函数不判断解剖真实性。",
        ],
    }


def classify_tendon_contact_transition(previous_contact_m, current_contact_m, *, movement_tolerance_m=1e-4):
    """根据接触点是否存在及其位移，给出接触/滑移候选状态。

    位移只代表世界坐标中的接触点变化，不能单独证明材料滑移。
    """
    if isinstance(movement_tolerance_m, bool) or not isinstance(movement_tolerance_m, (int, float)):
        raise TendonWrapPathError("movement_tolerance_m 必须是有限非负数")
    tolerance = float(movement_tolerance_m)
    if not math.isfinite(tolerance) or not 0.0 <= tolerance <= 0.1:
        raise TendonWrapPathError("movement_tolerance_m 必须在 0 到 0.1 米之间")
    try:
        previous = None if previous_contact_m is None else _vec3(previous_contact_m, "previous_contact_m")
        current = None if current_contact_m is None else _vec3(current_contact_m, "current_contact_m")
    except SurfaceGeometryError as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if previous is None and current is None:
        return {"status": "contact_inactive", "contact_point_displacement_m": None}
    if previous is None:
        return {"status": "contact_engaged_candidate", "contact_point_displacement_m": None}
    if current is None:
        return {"status": "contact_disengaged_candidate", "contact_point_displacement_m": None}
    displacement = _distance(previous, current)
    return {
        "status": "contact_sticking_candidate" if displacement <= tolerance else "contact_sliding_candidate",
        "contact_point_displacement_m": displacement,
        "movement_tolerance_m": tolerance,
        "interpretation": "仅为世界坐标接触点位移分类，不等同于材料坐标系中的真实滑移证明。",
    }
