"""离散三角网格边图肌腱绕骨候选；不构成连续测地线或解剖学验证。"""
from __future__ import annotations
import heapq, math
from app.ai.surface_bvh import closest_point_on_bvh, segment_bvh_intersection
from app.ai.surface_collision import SurfaceGeometryError, _triangle_barycentric, _vec3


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




def build_tendon_path_chain_candidate(
    start_anchor_m, end_anchor_m, bone_bvh, *,
    maximum_mesh_vertices=200000, maximum_corridors=16,
    maximum_face_transitions=64, maximum_expansions=100000,
    maximum_sweeps=32, projection_tolerance_m=1e-7,
    optimization_tolerance_m=1e-10,
):
    """组合自由肌腱段与连续骨面走廊，形成端点完整的肌腱路径候选。

    首先用独立锚点到骨面投影检查自由段首次接触，再在投影点之间
    搜索并优化有界三角面走廊。结果仍是点路径几何候选，不是实体肌腱
    接触力学或解剖真实性证明。
    """
    wrap = build_tendon_wrap_candidate(
        start_anchor_m, end_anchor_m, bone_bvh,
        projection_tolerance_m=projection_tolerance_m,
        maximum_mesh_vertices=maximum_mesh_vertices,
    )
    surface = build_tendon_surface_path_candidate(
        wrap["surface_contact_start_m"], wrap["surface_contact_end_m"],
        bone_bvh, [wrap["start_face_index"]], [wrap["end_face_index"]],
        maximum_corridors=maximum_corridors,
        maximum_face_transitions=maximum_face_transitions,
        maximum_expansions=maximum_expansions,
        maximum_sweeps=maximum_sweeps,
        optimization_tolerance_m=optimization_tolerance_m,
    )
    if surface["status"] != "generated_corridor_path_candidate":
        return {
            "status": surface["status"],
            "free_segment_candidate": wrap,
            "surface_candidate": surface,
            "search_complete": (
                surface.get("search_complete")
                if isinstance(surface.get("search_complete"), bool) else False
            ),
            "limitations": [
                "自由段首次接触检查已通过，但当前预算内未获得连续骨面路径候选。",
                "失败不代表整个骨面不存在其他可行路径。",
            ],
        }
    surface_points = surface["selected_candidate"]["path_points_m"]
    full_points = [list(_vec3(start_anchor_m, "start_anchor_m"))]
    for point in surface_points:
        parsed = list(_vec3(point, "surface_path_point_m"))
        if _distance(full_points[-1], parsed) > projection_tolerance_m:
            full_points.append(parsed)
    final_anchor = list(_vec3(end_anchor_m, "end_anchor_m"))
    if _distance(full_points[-1], final_anchor) > projection_tolerance_m:
        full_points.append(final_anchor)
    if len(full_points) < 2:
        raise TendonWrapPathError("完整肌腱路径退化为零长度")
    total_length = sum(_distance(full_points[i], full_points[i + 1]) for i in range(len(full_points) - 1))
    selected = {
        "status": "continuous_surface_with_free_segments_candidate",
        "path_points_m": full_points,
        "surface_path_points_m": surface_points,
        "surface_face_corridor": surface["selected_candidate"]["face_corridor"],
        "surface_path_length_m": surface["selected_candidate"]["path_length_m"],
        "free_segment_count": wrap["free_segment_count"],
        "path_length_m": total_length,
        "start_anchor_m": list(_vec3(start_anchor_m, "start_anchor_m")),
        "end_anchor_m": list(_vec3(end_anchor_m, "end_anchor_m")),
        "surface_contact_start_m": wrap["surface_contact_start_m"],
        "surface_contact_end_m": wrap["surface_contact_end_m"],
        "crossing_stationarity_residuals": surface["selected_candidate"]["crossing_stationarity_residuals"],
        "limitations": [
            "完整路径由两个自由段和指定三角面走廊内的连续折线段组成。",
            "自由段仅检查到最近投影点的首次表面接触；骨面段只优化有界搜索找到的面走廊。",
            "面走廊搜索被截断时，未检查走廊可能包含更短路径；不保证全局最短测地线。",
            "点路径不包含肌腱有限横截面，不证明实体无穿透或解剖包裹正确。",
            "未求解接触压力、摩擦、张力平衡、材料坐标滑移或软组织变形。",
        ],
    }
    return {
        "status": "generated_tendon_path_chain_candidate",
        "selected_candidate": selected,
        "free_segment_candidate": wrap,
        "surface_candidate": surface,
        "search_complete": surface["search_complete"],
        "path_length_m": total_length,
        "limitations": selected["limitations"],
    }


def build_tendon_surface_corridor_candidate(
    start_point_m, end_point_m, bone_bvh, face_corridor, *,
    maximum_sweeps=32, optimization_tolerance_m=1e-10,
):
    """在调用方指定的相邻三角面走廊内优化连续折线路径。

    每个跨面点被限制在相邻三角形的公共边上；每段路径位于对应
    三角形平面内。该方法只优化给定走廊，不搜索全局最短面序列。
    """
    from app.ai.surface_bvh import TriangleMeshBVH
    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise TendonWrapPathError("bone_bvh 必须是经过校验的 TriangleMeshBVH")
    if not isinstance(face_corridor, (list, tuple)) or not 1 <= len(face_corridor) <= 512:
        raise TendonWrapPathError("face_corridor 必须包含 1 到 512 个三角面索引")
    if any(isinstance(i, bool) or not isinstance(i, int) for i in face_corridor):
        raise TendonWrapPathError("face_corridor 只能包含整数面索引")
    if len(set(face_corridor)) != len(face_corridor):
        raise TendonWrapPathError("face_corridor 不得重复面索引")
    faces = bone_bvh.surface.triangles
    if any(i < 0 or i >= len(faces) for i in face_corridor):
        raise TendonWrapPathError("face_corridor 包含越界面索引")
    if isinstance(maximum_sweeps, bool) or not isinstance(maximum_sweeps, int) or not 1 <= maximum_sweeps <= 256:
        raise TendonWrapPathError("maximum_sweeps 必须在 1 到 256 之间")
    if isinstance(optimization_tolerance_m, bool) or not isinstance(optimization_tolerance_m, (int, float)):
        raise TendonWrapPathError("optimization_tolerance_m 必须是有限正数")
    tol = float(optimization_tolerance_m)
    if not math.isfinite(tol) or not 1e-12 <= tol <= 1e-5:
        raise TendonWrapPathError("optimization_tolerance_m 必须在 1e-12 到 1e-5 米之间")
    try:
        start = _vec3(start_point_m, "start_point_m")
        end = _vec3(end_point_m, "end_point_m")
    except SurfaceGeometryError as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if _distance(start, end) <= 1e-12:
        raise TendonWrapPathError("连续走廊路径两端必须不同")

    surface = bone_bvh.surface
    for point, face_index, label in (
        (start, face_corridor[0], "start_point_m"),
        (end, face_corridor[-1], "end_point_m"),
    ):
        face = faces[face_index]
        a, b, c = (surface.vertices_m[v] for v in face)
        bary = _triangle_barycentric(point, a, b, c)
        if bary is None or min(bary) < -1e-8 or max(bary) > 1.0 + 1e-8:
            raise TendonWrapPathError(f"{label} 不在走廊端部三角面内")
        projected = tuple(bary[0] * a[k] + bary[1] * b[k] + bary[2] * c[k] for k in range(3))
        if _distance(point, projected) > 1e-8:
            raise TendonWrapPathError(f"{label} 不在走廊端部三角面平面内")

    edges = []
    for left_index, right_index in zip(face_corridor, face_corridor[1:]):
        shared = sorted(set(faces[left_index]).intersection(faces[right_index]))
        if len(shared) != 2:
            raise TendonWrapPathError("face_corridor 中相邻三角面必须共享且仅共享一条边")
        a, b = (surface.vertices_m[v] for v in shared)
        if _distance(a, b) <= 1e-12:
            raise TendonWrapPathError("走廊公共边长度无效")
        edges.append((a, b))

    def point_at(edge, parameter):
        a, b = edge
        return tuple(a[k] + parameter * (b[k] - a[k]) for k in range(3))

    parameters = [0.5] * len(edges)

    def points_for(values):
        return [start] + [point_at(edge, value) for edge, value in zip(edges, values)] + [end]

    def length_for(values):
        points = points_for(values)
        return sum(_distance(points[i], points[i + 1]) for i in range(len(points) - 1))

    # 坐标下降；每个参数的一维目标为两段欧氏距离之和，使用黄金分割
    # 在闭区间 [0,1] 上求该坐标的确定性近似最小值。
    golden = (math.sqrt(5.0) - 1.0) / 2.0
    for _ in range(maximum_sweeps):
        previous_length = length_for(parameters)
        for index in range(len(parameters)):
            low, high = 0.0, 1.0
            x1 = high - golden * (high - low)
            x2 = low + golden * (high - low)
            candidate = parameters[:]
            candidate[index] = x1
            f1 = length_for(candidate)
            candidate[index] = x2
            f2 = length_for(candidate)
            for _iteration in range(64):
                if f1 <= f2:
                    high, x2, f2 = x2, x1, f1
                    x1 = high - golden * (high - low)
                    candidate[index] = x1
                    f1 = length_for(candidate)
                else:
                    low, x1, f1 = x1, x2, f2
                    x2 = low + golden * (high - low)
                    candidate[index] = x2
                    f2 = length_for(candidate)
            parameters[index] = (low + high) * 0.5
        current_length = length_for(parameters)
        if previous_length - current_length <= tol:
            break

    path_points = points_for(parameters)
    # 对每个跨边点计算路径长度沿公共边参数的归一化一阶导数。
    # 该残差用于诊断固定走廊内的驻点程度，不是全局最优证明。
    crossing_stationarity = []
    for index, edge in enumerate(edges):
        previous_point = path_points[index]
        crossing_point = path_points[index + 1]
        next_point = path_points[index + 2]
        left_length = _distance(previous_point, crossing_point)
        right_length = _distance(crossing_point, next_point)
        edge_length = _distance(edge[0], edge[1])
        if min(left_length, right_length, edge_length) <= 1e-12:
            residual = None
        else:
            gradient = tuple(
                (crossing_point[k] - previous_point[k]) / left_length
                + (crossing_point[k] - next_point[k]) / right_length
                for k in range(3)
            )
            edge_direction = tuple(
                (edge[1][k] - edge[0][k]) / edge_length for k in range(3)
            )
            residual = abs(sum(gradient[k] * edge_direction[k] for k in range(3)))
        crossing_stationarity.append(residual)
    finite_residuals = [value for value in crossing_stationarity if value is not None]
    max_stationarity = max(finite_residuals, default=None)
    # 每段必须位于其对应的凸三角形内；公共边交点由参数化构造保证。
    for segment_index, face_index in enumerate(face_corridor):
        face = faces[face_index]
        a, b, c = (surface.vertices_m[v] for v in face)
        for point in (path_points[segment_index], path_points[segment_index + 1]):
            bary = _triangle_barycentric(point, a, b, c)
            if bary is None or min(bary) < -1e-8 or max(bary) > 1.0 + 1e-8:
                raise TendonWrapPathError("优化路径离开指定三角面走廊")
    length = length_for(parameters)
    return {
        "status": "continuous_face_corridor_candidate",
        "path_points_m": [list(point) for point in path_points],
        "face_corridor": list(face_corridor),
        "edge_crossing_parameters": list(parameters),
        "path_length_m": length,
        "crossing_stationarity_residuals": crossing_stationarity,
        "maximum_crossing_stationarity_residual": max_stationarity,
        "optimization": "fixed_corridor_coordinate_descent_with_golden_section",
        "limitations": [
            "路径在指定三角面走廊内连续，并由各面内直线段组成；只得到该走廊内的局部优化候选。",
            "未搜索其他面走廊，因此不保证全局最短测地线。",
            "未求解肌腱有限横截面、接触压力、摩擦、张力平衡、材料坐标滑移或组织变形。",
            "端点和网格必须来自独立验证的米制骨骼资产；本函数不判断解剖真实性。",
        ],
    }




def generate_tendon_surface_corridors(
    bone_bvh, start_face_indices, end_face_indices, *,
    maximum_corridors=16, maximum_face_transitions=64, maximum_expansions=100000,
):
    """在三角面邻接图上生成有界的简单面走廊候选。

    采用确定性广度优先枚举；返回的是拓扑候选，不是几何最短路径排序。
    """
    from collections import deque
    from app.ai.surface_bvh import TriangleMeshBVH
    if not isinstance(bone_bvh, TriangleMeshBVH):
        raise TendonWrapPathError("bone_bvh 必须是经过校验的 TriangleMeshBVH")
    def indices(values, label):
        if not isinstance(values, (list, tuple)) or not values:
            raise TendonWrapPathError(f"{label} 必须是非空面索引列表")
        result = []
        for value in values:
            if isinstance(value, bool) or not isinstance(value, int):
                raise TendonWrapPathError(f"{label} 只能包含整数")
            if value < 0 or value >= len(bone_bvh.surface.triangles):
                raise TendonWrapPathError(f"{label} 包含越界面索引")
            if value not in result:
                result.append(value)
        return sorted(result)
    starts = indices(start_face_indices, "start_face_indices")
    ends = set(indices(end_face_indices, "end_face_indices"))
    for value, label, low, high in (
        (maximum_corridors, "maximum_corridors", 1, 256),
        (maximum_face_transitions, "maximum_face_transitions", 1, 512),
        (maximum_expansions, "maximum_expansions", 1, 1000000),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise TendonWrapPathError(f"{label} 必须在 {low} 到 {high} 之间")
    edge_faces = {}
    for face_index, face in enumerate(bone_bvh.surface.triangles):
        for a, b in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            edge_faces.setdefault((min(a, b), max(a, b)), []).append(face_index)
    adjacency = [set() for _ in bone_bvh.surface.triangles]
    for owners in edge_faces.values():
        if len(owners) == 2:
            left, right = owners
            adjacency[left].add(right)
            adjacency[right].add(left)
    queue = deque((start, (start,)) for start in starts)
    corridors, expansions, truncated = [], 0, False
    while queue and len(corridors) < maximum_corridors:
        face, path = queue.popleft()
        if face in ends:
            corridors.append(list(path))
            continue
        if len(path) - 1 >= maximum_face_transitions:
            continue
        for neighbor in sorted(adjacency[face]):
            if neighbor in path:
                continue
            if expansions >= maximum_expansions:
                truncated = True
                queue.clear()
                break
            expansions += 1
            queue.append((neighbor, path + (neighbor,)))
    if queue:
        truncated = True
    return {
        "status": "bounded_face_corridor_candidates",
        "face_corridors": corridors,
        "candidate_count": len(corridors),
        "expansions": expansions,
        "truncated": truncated,
        "limitations": [
            "仅在共享恰好两面的边构成的面邻接图上枚举简单路径；非流形边不会作为通道。",
            "广度优先优先返回面转换次数较少的走廊，不代表三维几何长度最短。",
            "结果受候选数、最大面转换数和扩展预算限制；未返回不代表不存在路径。",
            "生成的走廊仍需端点面内校验和连续路径几何优化。",
        ],
    }


def search_tendon_surface_corridors(
    start_point_m, end_point_m, bone_bvh, face_corridors, *,
    maximum_corridors=64, maximum_sweeps=32, optimization_tolerance_m=1e-10,
):
    """比较调用方提供的多条面走廊；不负责发现或证明全局最优走廊。"""
    if not isinstance(face_corridors, (list, tuple)) or not 1 <= len(face_corridors) <= 64:
        raise TendonWrapPathError("face_corridors 必须包含 1 到 64 条候选走廊")
    if isinstance(maximum_corridors, bool) or not isinstance(maximum_corridors, int) or not 1 <= maximum_corridors <= 64:
        raise TendonWrapPathError("maximum_corridors 必须在 1 到 64 之间")
    if len(face_corridors) > maximum_corridors:
        raise TendonWrapPathError("候选走廊数量超过 maximum_corridors 预算")
    valid = []
    rejected = []
    for index, corridor in enumerate(face_corridors):
        try:
            candidate = build_tendon_surface_corridor_candidate(
                start_point_m, end_point_m, bone_bvh, corridor,
                maximum_sweeps=maximum_sweeps,
                optimization_tolerance_m=optimization_tolerance_m,
            )
            valid.append((candidate["path_length_m"], index, candidate))
        except TendonWrapPathError as exc:
            rejected.append({"candidate_index": index, "reason": str(exc)})
    if not valid:
        raise TendonWrapPathError(
            "所有候选面走廊均无效：" + "; ".join(item["reason"] for item in rejected[:8])
        )
    valid.sort(key=lambda item: (item[0], item[1]))
    best_length, best_index, best = valid[0]
    return {
        "status": "best_supplied_corridor_candidate",
        "selected_candidate_index": best_index,
        "selected_candidate": best,
        "valid_candidate_count": len(valid),
        "rejected_candidates": rejected,
        "candidate_lengths_m": [
            {"candidate_index": index, "path_length_m": length}
            for length, index, _candidate in sorted(valid, key=lambda item: item[1])
        ],
        "limitations": [
            "仅比较调用方提供且通过验证的面走廊；未枚举整个网格的所有可能走廊。",
            "所选结果是已提供候选中的最短值，不构成全局最短测地线路径证明。",
            "每条走廊仍使用坐标下降近似优化，不能据此证明全局最优或精确数值误差界。",
            "不包含肌腱实体厚度、摩擦、张力平衡、材料坐标滑移或组织变形。",
        ],
    }



def build_tendon_surface_path_candidate(
    start_point_m, end_point_m, bone_bvh,
    start_face_indices, end_face_indices, *,
    maximum_corridors=16, maximum_face_transitions=64,
    maximum_expansions=100000, maximum_sweeps=32,
    optimization_tolerance_m=1e-10,
):
    """自动生成面走廊并优化候选路径的统一入口。

    返回结果只覆盖有界搜索实际生成的走廊；truncated=True 表示搜索未穷尽。
    """
    if isinstance(maximum_corridors, bool) or not isinstance(maximum_corridors, int) or not 1 <= maximum_corridors <= 64:
        raise TendonWrapPathError("maximum_corridors 必须在 1 到 64 之间")
    generated = generate_tendon_surface_corridors(
        bone_bvh, start_face_indices, end_face_indices,
        maximum_corridors=maximum_corridors,
        maximum_face_transitions=maximum_face_transitions,
        maximum_expansions=maximum_expansions,
    )
    if not generated["face_corridors"]:
        return {
            "status": "no_corridor_candidate",
            "generation": generated,
            "search": None,
            "limitations": [
                "在当前面邻接图和搜索预算内未生成可用走廊；不代表几何空间中不存在可行路径。",
                "起点和终点必须位于其指定端部三角面内。",
            ],
        }
    try:
        searched = search_tendon_surface_corridors(
            start_point_m, end_point_m, bone_bvh, generated["face_corridors"],
            maximum_corridors=maximum_corridors,
            maximum_sweeps=maximum_sweeps,
            optimization_tolerance_m=optimization_tolerance_m,
        )
    except TendonWrapPathError as exc:
        return {
            "status": "no_valid_geometry_candidate",
            "generation": generated,
            "search": None,
            "error": str(exc),
            "limitations": [
                "拓扑走廊已生成，但没有候选通过端点面内和连续几何校验。",
                "该结果不代表整个骨骼表面不存在其他可行路径。",
            ],
        }
    return {
        "status": "generated_corridor_path_candidate",
        "selected_candidate": searched["selected_candidate"],
        "selected_candidate_index": searched["selected_candidate_index"],
        "generation": generated,
        "search": searched,
        "search_complete": not generated["truncated"],
        "limitations": [
            "结果仅来自有界面邻接图搜索生成的候选走廊。",
            "若 generation.truncated 为真，未检查的走廊可能包含更短路径。",
            "每条走廊的路径仍是坐标下降优化候选，不是全局最短测地线证明。",
            "未求解肌腱有限横截面、接触压力、摩擦、张力平衡、材料坐标滑移或组织变形。",
        ],
    }



def track_tendon_surface_material_point(
    reference_triangle_vertices_m, current_triangle_vertices_m,
    barycentric_coordinates, *,
    degeneracy_tolerance_m=1e-12,
):
    """沿同一三角面材料坐标追踪接触候选点。

    barycentric_coordinates 固定于参考三角面顶点顺序；当前三角面必须
    使用相同顶点身份与顺序。该函数不推断材料滑移或接触力。
    """
    try:
        reference = tuple(_vec3(point, "reference_triangle_vertex") for point in reference_triangle_vertices_m)
        current = tuple(_vec3(point, "current_triangle_vertex") for point in current_triangle_vertices_m)
    except (SurfaceGeometryError, TypeError) as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if len(reference) != 3 or len(current) != 3:
        raise TendonWrapPathError("参考和当前三角面必须各包含三个顶点")
    if isinstance(degeneracy_tolerance_m, bool) or not isinstance(degeneracy_tolerance_m, (int, float)):
        raise TendonWrapPathError("degeneracy_tolerance_m 必须是有限正数")
    tolerance = float(degeneracy_tolerance_m)
    if not math.isfinite(tolerance) or not 1e-15 <= tolerance <= 1e-6:
        raise TendonWrapPathError("degeneracy_tolerance_m 超出允许范围")
    if not isinstance(barycentric_coordinates, (list, tuple)) or len(barycentric_coordinates) != 3:
        raise TendonWrapPathError("barycentric_coordinates 必须包含三个有限数值")
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) for value in barycentric_coordinates):
        raise TendonWrapPathError("重心坐标必须是有限数值")
    weights = tuple(float(value) for value in barycentric_coordinates)
    if min(weights) < -1e-10 or max(weights) > 1.0 + 1e-10 or abs(sum(weights) - 1.0) > 1e-8:
        raise TendonWrapPathError("重心坐标必须位于三角面内且总和为一")
    def area_twice(vertices):
        u = tuple(vertices[1][i] - vertices[0][i] for i in range(3))
        v = tuple(vertices[2][i] - vertices[0][i] for i in range(3))
        cross = (
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        )
        return math.sqrt(sum(value * value for value in cross))
    if area_twice(reference) <= tolerance or area_twice(current) <= tolerance:
        raise TendonWrapPathError("参考或当前三角面退化，不能追踪材料点")
    reference_point = tuple(sum(weights[j] * reference[j][i] for j in range(3)) for i in range(3))
    current_point = tuple(sum(weights[j] * current[j][i] for j in range(3)) for i in range(3))
    return {
        "status": "barycentric_material_point_tracked",
        "barycentric_coordinates": list(weights),
        "reference_point_m": list(reference_point),
        "current_point_m": list(current_point),
        "world_displacement_m": list(current_point[i] - reference_point[i] for i in range(3)),
        "world_displacement_length_m": _distance(reference_point, current_point),
        "limitations": [
            "仅当参考和当前三角面的顶点身份、顺序与拓扑对应关系保持不变时，重心坐标才代表同一离散材料点。",
            "世界位移包含骨面整体运动与局部形变，不等同于肌腱相对骨面的材料滑移。",
            "未求解接触状态、摩擦、法向压力、肌腱张力或组织变形。",
        ],
    }




def compute_tendon_bone_relative_contact_motion(
    reference_bone_triangle_m, current_bone_triangle_m,
    bone_material_barycentric_coordinates,
    reference_tendon_contact_m, current_tendon_contact_m, *,
    degeneracy_tolerance_m=1e-12,
):
    """在随骨面旋转的局部材料坐标系中计算肌腱相对运动。

    使用三角面第一条边定义局部切向轴、面法向定义第三轴。
    这样骨面刚体旋转时，不会把共同旋转误判为相对滑移。
    结果仍只是运动学差值，不求解接触力或摩擦。
    """
    try:
        reference_vertices = tuple(_vec3(point, "reference_bone_triangle_vertex") for point in reference_bone_triangle_m)
        current_vertices = tuple(_vec3(point, "current_bone_triangle_vertex") for point in current_bone_triangle_m)
        tendon_reference = _vec3(reference_tendon_contact_m, "reference_tendon_contact_m")
        tendon_current = _vec3(current_tendon_contact_m, "current_tendon_contact_m")
    except (SurfaceGeometryError, TypeError) as exc:
        raise TendonWrapPathError(str(exc)) from exc
    if len(reference_vertices) != 3 or len(current_vertices) != 3:
        raise TendonWrapPathError("参考和当前骨面三角形必须各包含三个顶点")

    bone_track = track_tendon_surface_material_point(
        reference_vertices, current_vertices,
        bone_material_barycentric_coordinates,
        degeneracy_tolerance_m=degeneracy_tolerance_m,
    )

    def dot(left, right):
        return sum(left[i] * right[i] for i in range(3))

    def subtract(left, right):
        return tuple(left[i] - right[i] for i in range(3))

    def cross(left, right):
        return (
            left[1] * right[2] - left[2] * right[1],
            left[2] * right[0] - left[0] * right[2],
            left[0] * right[1] - left[1] * right[0],
        )

    def normalize(vector, label):
        magnitude = math.sqrt(dot(vector, vector))
        if magnitude <= float(degeneracy_tolerance_m):
            raise TendonWrapPathError(f"{label}退化，不能建立接触局部坐标系")
        return tuple(value / magnitude for value in vector)

    def local_frame(vertices, label):
        tangent_x = normalize(subtract(vertices[1], vertices[0]), f"{label}第一边")
        normal = normalize(cross(
            subtract(vertices[1], vertices[0]),
            subtract(vertices[2], vertices[0]),
        ), f"{label}三角面")
        tangent_y = normalize(cross(normal, tangent_x), f"{label}第二切向轴")
        return tangent_x, tangent_y, normal

    reference_frame = local_frame(reference_vertices, "参考骨面")
    current_frame = local_frame(current_vertices, "当前骨面")
    reference_relative = subtract(tendon_reference, tuple(bone_track["reference_point_m"]))
    current_relative = subtract(tendon_current, tuple(bone_track["current_point_m"]))

    def project(vector, frame):
        return tuple(dot(vector, axis) for axis in frame)

    reference_local = project(reference_relative, reference_frame)
    current_local = project(current_relative, current_frame)
    relative_change_local = tuple(current_local[i] - reference_local[i] for i in range(3))
    normal_component = relative_change_local[2]
    tangential = (relative_change_local[0], relative_change_local[1], 0.0)
    reference_gap = reference_local[2]
    current_gap = current_local[2]
    return {
        "status": "relative_contact_kinematics_candidate",
        "coordinate_frame": "bone_triangle_corotational_material_frame",
        "bone_material_point": bone_track,
        "reference_relative_separation_m": list(reference_relative),
        "current_relative_separation_m": list(current_relative),
        "reference_local_separation_m": list(reference_local),
        "current_local_separation_m": list(current_local),
        "relative_displacement_m": list(relative_change_local),
        "relative_displacement_length_m": math.sqrt(dot(relative_change_local, relative_change_local)),
        "tangential_relative_displacement_m": list(tangential),
        "tangential_relative_displacement_length_m": math.sqrt(dot(tangential, tangential)),
        "normal_relative_displacement_m": normal_component,
        "reference_signed_normal_gap_m": reference_gap,
        "current_signed_normal_gap_m": current_gap,
        "current_surface_normal": list(current_frame[2]),
        "current_tangent_basis": [list(current_frame[0]), list(current_frame[1])],
        "limitations": [
            "假设参考和当前三角面顶点身份、顺序及拓扑对应关系一致，重心坐标追踪同一骨面材料点。",
            "相对位移以三角面随体局部材料坐标分量表示；三角形第一边定义切向基准，网格边方向会影响切向分量方向。",
            "对纯刚体旋转采用随体坐标比较，可消除共同旋转；非刚性变形仍受离散三角面局部基底近似影响。",
            "相对切向位移只是滑移运动学候选，不证明接触成立或发生真实摩擦滑动。",
            "法向间隙是点间有符号距离，不包含肌腱半径、软组织厚度、实体穿透检测或接触压力。",
            "未求解摩擦、张力平衡、接触互补条件或组织变形。",
        ],
    }


def classify_tendon_contact_kinematic_state(
    relative_contact_report, *,
    gap_tolerance_m=1e-4, tangential_motion_tolerance_m=1e-4,
):
    """根据相对运动学报告分类接触状态候选，不求解接触力学。

    间隙为正表示肌腱接触点位于当前三角面法向正侧；负值表示点间几何
    穿入候选。此点模型不含肌腱半径，不能作为实体穿透结论。
    """
    if not isinstance(relative_contact_report, dict) or relative_contact_report.get("status") != "relative_contact_kinematics_candidate":
        raise TendonWrapPathError("relative_contact_report 不是有效的相对接触运动学报告")
    def tolerance(value, name):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TendonWrapPathError(f"{name} 必须是有限正数")
        number = float(value)
        if not math.isfinite(number) or not 1e-12 <= number <= 0.1:
            raise TendonWrapPathError(f"{name} 必须在 1e-12 到 0.1 米之间")
        return number
    gap_tol = tolerance(gap_tolerance_m, "gap_tolerance_m")
    motion_tol = tolerance(tangential_motion_tolerance_m, "tangential_motion_tolerance_m")
    gap = relative_contact_report.get("current_signed_normal_gap_m")
    tangential = relative_contact_report.get("tangential_relative_displacement_length_m")
    for value, name in ((gap, "current_signed_normal_gap_m"), (tangential, "tangential_relative_displacement_length_m")):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise TendonWrapPathError(f"运动学报告缺少有效的 {name}")
    gap, tangential = float(gap), float(tangential)
    if gap > gap_tol:
        status = "separated_candidate"
    elif gap < -gap_tol:
        status = "geometric_penetration_candidate"
    elif tangential <= motion_tol:
        status = "sticking_kinematics_candidate"
    else:
        status = "sliding_kinematics_candidate"
    return {
        "status": status,
        "current_signed_normal_gap_m": gap,
        "tangential_relative_displacement_length_m": tangential,
        "gap_tolerance_m": gap_tol,
        "tangential_motion_tolerance_m": motion_tol,
        "limitations": [
            "这是基于点间有符号间隙和离散时间切向相对位移的几何候选分类，不是接触力学求解。",
            "未包含肌腱横截面、骨面曲率、软组织厚度或连续时间轨迹；负间隙不等于已证明实体穿透。",
            "未计算法向接触力、摩擦力、摩擦系数、张力平衡或能量耗散。",
            "粘着/滑动候选只反映本次采样间隔的运动学阈值，不代表库仑摩擦状态。",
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
