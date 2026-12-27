"""离散三角网格边图肌腱绕骨候选；不构成连续测地线或解剖学验证。"""
from __future__ import annotations
import heapq, math
from app.ai.surface_bvh import closest_point_on_bvh, segment_bvh_intersection
from app.ai.surface_collision import SurfaceGeometryError, _vec3


class TendonWrapPathError(ValueError):
    """肌腱绕行候选路径错误。"""


def _distance(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def build_tendon_wrap_candidate(start_anchor_m, end_anchor_m, bone_bvh, *, projection_tolerance_m=1e-7, maximum_mesh_vertices=200000):
    """端点最近投影后，在网格边图上执行 Dijkstra，返回离散路径候选。"""
    from app.ai.surface_bvh import TriangleMeshBVH
    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise TendonWrapPathError("bone_bvh 必须是经过校验的 TriangleMeshBVH")
    if isinstance(maximum_mesh_vertices, bool) or not isinstance(maximum_mesh_vertices, int) or not 3 <= maximum_mesh_vertices <= 200000:
        raise TendonWrapPathError("maximum_mesh_vertices 必须在 3 到 200000 之间")
    surface = bone_bvh.surface
    if len(surface.vertices_m) > maximum_mesh_vertices:
        raise TendonWrapPathError("网格顶点数超过绕行候选计算预算")
    if isinstance(projection_tolerance_m, bool) or not isinstance(projection_tolerance_m, (int, float)):
        raise TendonWrapPathError("projection_tolerance_m 必须是有限正数")
    tol = float(projection_tolerance_m)
    if not math.isfinite(tol) or not 1e-10 <= tol <= 1e-3:
        raise TendonWrapPathError("projection_tolerance_m 必须在 1e-10 到 1e-3 米之间")
    try:
        start, end = _vec3(start_anchor_m, "start_anchor_m"), _vec3(end_anchor_m, "end_anchor_m")
    except SurfaceGeometryError as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if _distance(start, end) <= 1e-12:
        raise TendonWrapPathError("肌腱两端锚点必须不同")
    sh, eh = closest_point_on_bvh(bone_bvh, start), closest_point_on_bvh(bone_bvh, end)
    if sh is None or eh is None:
        raise TendonWrapPathError("骨骼网格没有可查询的表面")
    sp, ep = tuple(sh["point_m"]), tuple(eh["point_m"])
    for anchor, projection in ((start, sp), (end, ep)):
        if _distance(anchor, projection) > tol:
            hit = segment_bvh_intersection(bone_bvh, anchor, projection)
            if hit is None or hit["fraction"] < 1.0 - 1e-8 or _distance(hit["point_m"], projection) > tol:
                raise TendonWrapPathError("自由段未能在指定投影点首次接触网格")

    n = len(surface.vertices_m)
    graph, seen = [[] for _ in range(n)], set()
    for face in surface.triangles:
        for a, b in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            edge = (min(a, b), max(a, b))
            if edge in seen:
                continue
            seen.add(edge)
            w = _distance(surface.vertices_m[edge[0]], surface.vertices_m[edge[1]])
            if not math.isfinite(w) or w <= 1e-12:
                raise TendonWrapPathError("网格边长度无效")
            graph[edge[0]].append((edge[1], w))
            graph[edge[1]].append((edge[0], w))
    sf, ef = surface.triangles[sh["face_index"]], surface.triangles[eh["face_index"]]
    dist, prev, queue = [math.inf] * n, [None] * n, []
    for v in sorted(sf):
        dist[v] = _distance(sp, surface.vertices_m[v])
        heapq.heappush(queue, (dist[v], v))
    targets = {v: _distance(surface.vertices_m[v], ep) for v in ef}
    best, target = math.inf, None
    while queue:
        cost, v = heapq.heappop(queue)
        if cost != dist[v] or cost >= best:
            continue
        if v in targets and (cost + targets[v] < best or (cost + targets[v] == best and (target is None or v < target))):
            best, target = cost + targets[v], v
        for u, w in graph[v]:
            alt = cost + w
            if alt < dist[u]:
                dist[u], prev[u] = alt, v
                heapq.heappush(queue, (alt, u))
    if target is None or not math.isfinite(best):
        raise TendonWrapPathError("两端投影点所在网格区域之间不存在边连通路径")
    route, v = [], target
    while v is not None:
        route.append(v)
        v = prev[v]
    route.reverse()
    surface_points = [sp] + [surface.vertices_m[v] for v in route] + [ep]
    compact = []
    for p in surface_points:
        if not compact or _distance(p, compact[-1]) > tol:
            compact.append(tuple(p))
    path = [start]
    for p in compact:
        if _distance(path[-1], p) > tol:
            path.append(p)
    if _distance(path[-1], end) > tol:
        path.append(end)
    if len(path) < 2:
        raise TendonWrapPathError("绕行候选路径退化为零长度")
    length = sum(_distance(path[i], path[i + 1]) for i in range(len(path) - 1))
    return {
        "status": "discrete_mesh_edge_candidate",
        "path_points_m": [list(p) for p in path],
        "surface_contact_start_m": list(sp), "surface_contact_end_m": list(ep),
        "start_face_index": sh["face_index"], "end_face_index": eh["face_index"],
        "surface_route_vertex_indices": route, "path_length_m": length,
        "surface_route_length_m": best,
        "free_segment_count": int(_distance(start, sp) > tol) + int(_distance(end, ep) > tol),
        "limitations": [
            "表面路径仅沿三角网格边图行进，是离散候选，不是连续曲面测地线。",
            "未求解接触切线、光滑曲率、摩擦、张力平衡、肌腱横截面或组织变形。",
            "最近点投影不代表真实解剖学包裹点；未证明肌腱实体连续无穿透。",
            "网格必须来自独立验证的米制骨骼资产；本函数不判断解剖真实性。",
        ],
    }


def classify_tendon_contact_transition(previous_contact_m, current_contact_m, *, movement_tolerance_m=1e-4):
    """按世界坐标接触点位移给出状态候选，不证明材料滑移。"""
    if isinstance(movement_tolerance_m, bool) or not isinstance(movement_tolerance_m, (int, float)):
        raise TendonWrapPathError("movement_tolerance_m 必须是有限非负数")
    tol = float(movement_tolerance_m)
    if not math.isfinite(tol) or not 0 <= tol <= 0.1:
        raise TendonWrapPathError("movement_tolerance_m 必须在 0 到 0.1 米之间")
    try:
        old = None if previous_contact_m is None else _vec3(previous_contact_m, "previous_contact_m")
        new = None if current_contact_m is None else _vec3(current_contact_m, "current_contact_m")
    except SurfaceGeometryError as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if old is None and new is None:
        return {"status": "contact_inactive", "contact_point_displacement_m": None}
    if old is None:
        return {"status": "contact_engaged_candidate", "contact_point_displacement_m": None}
    if new is None:
        return {"status": "contact_disengaged_candidate", "contact_point_displacement_m": None}
    delta = _distance(old, new)
    return {
        "status": "contact_sticking_candidate" if delta <= tol else "contact_sliding_candidate",
        "contact_point_displacement_m": delta, "movement_tolerance_m": tol,
        "interpretation": "仅为世界坐标接触点位移分类，不等同于材料坐标系中的真实滑移证明。",
    }
