"""用于沙盒几何的经过校验三角网格邻近查询与线段查询。

本模块提供几何基础能力，并非完整刚体碰撞求解器。它不会隐式加载资产，也不会输出现实设备控制指令。
"""
from __future__ import annotations

import math
from dataclasses import dataclass


class SurfaceGeometryError(ValueError):
    """当三角表面或查询输入格式错误时抛出。"""


@dataclass(frozen=True, init=False)
class TriangleMeshSurface:
    vertices_m: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]


def _vec3(value, label: str, *, bound: float = 100000.0) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SurfaceGeometryError(f"{label} must contain exactly three numbers")
    result = []
    for component in value:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise SurfaceGeometryError(f"{label} must contain finite bounded numbers")
        try:
            number = float(component)
        except OverflowError as exc:
            raise SurfaceGeometryError(f"{label} must contain finite bounded numbers") from exc
        if not math.isfinite(number) or abs(number) > bound:
            raise SurfaceGeometryError(f"{label} must contain finite bounded numbers")
        result.append(number)
    return tuple(result)


def build_triangle_mesh_surface(vertices_m, triangles) -> TriangleMeshSurface:
    """校验并冻结一个使用米制坐标、带索引的三角表面。"""
    if not isinstance(vertices_m, (list, tuple)) or not 3 <= len(vertices_m) <= 200000:
        raise SurfaceGeometryError("vertices_m must contain 3 to 200000 vertices")
    if not isinstance(triangles, (list, tuple)) or not 1 <= len(triangles) <= 400000:
        raise SurfaceGeometryError("triangles must contain 1 to 400000 faces")
    vertices = tuple(_vec3(vertex, f"vertices_m[{index}]") for index, vertex in enumerate(vertices_m))
    faces = []
    for face_index, face in enumerate(triangles):
        if not isinstance(face, (list, tuple)) or len(face) != 3:
            raise SurfaceGeometryError(f"triangles[{face_index}] must contain three indices")
        if any(isinstance(index, bool) or not isinstance(index, int) for index in face):
            raise SurfaceGeometryError(f"triangles[{face_index}] indices must be integers")
        a, b, c = face
        if any(index < 0 or index >= len(vertices) for index in (a, b, c)):
            raise SurfaceGeometryError(f"triangles[{face_index}] contains an out-of-range index")
        if len({a, b, c}) != 3:
            raise SurfaceGeometryError(f"triangles[{face_index}] repeats a vertex index")
        ab = tuple(vertices[b][axis] - vertices[a][axis] for axis in range(3))
        ac = tuple(vertices[c][axis] - vertices[a][axis] for axis in range(3))
        cross = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        if sum(value * value for value in cross) <= 1e-24:
            raise SurfaceGeometryError(f"triangles[{face_index}] is degenerate")
        faces.append((a, b, c))
    # 将对象构建限制在此校验器之后，防止调用方直接调用 dataclass 构造器，
    # 创建未经检查的三角表面。
    surface = object.__new__(TriangleMeshSurface)
    object.__setattr__(surface, "vertices_m", vertices)
    object.__setattr__(surface, "triangles", tuple(faces))
    return surface


def _closest_point_triangle(point, a, b, c):
    """返回最近点及其重心坐标（使用 Ericson 区域判定法）。"""
    ab = tuple(b[i] - a[i] for i in range(3))
    ac = tuple(c[i] - a[i] for i in range(3))
    ap = tuple(point[i] - a[i] for i in range(3))
    dot_ab_ap = sum(ab[i] * ap[i] for i in range(3))
    dot_ac_ap = sum(ac[i] * ap[i] for i in range(3))
    if dot_ab_ap <= 0.0 and dot_ac_ap <= 0.0:
        return a, (1.0, 0.0, 0.0)

    bp = tuple(point[i] - b[i] for i in range(3))
    dot_ab_bp = sum(ab[i] * bp[i] for i in range(3))
    dot_ac_bp = sum(ac[i] * bp[i] for i in range(3))
    if dot_ab_bp >= 0.0 and dot_ac_bp <= dot_ab_bp:
        return b, (0.0, 1.0, 0.0)

    vc = dot_ab_ap * dot_ac_bp - dot_ab_bp * dot_ac_ap
    if vc <= 0.0 and dot_ab_ap >= 0.0 and dot_ab_bp <= 0.0:
        v = dot_ab_ap / (dot_ab_ap - dot_ab_bp)
        return tuple(a[i] + v * ab[i] for i in range(3)), (1.0 - v, v, 0.0)

    cp = tuple(point[i] - c[i] for i in range(3))
    dot_ab_cp = sum(ab[i] * cp[i] for i in range(3))
    dot_ac_cp = sum(ac[i] * cp[i] for i in range(3))
    if dot_ac_cp >= 0.0 and dot_ab_cp <= dot_ac_cp:
        return c, (0.0, 0.0, 1.0)

    vb = dot_ab_cp * dot_ac_ap - dot_ab_ap * dot_ac_cp
    if vb <= 0.0 and dot_ac_ap >= 0.0 and dot_ac_cp <= 0.0:
        w = dot_ac_ap / (dot_ac_ap - dot_ac_cp)
        return tuple(a[i] + w * ac[i] for i in range(3)), (1.0 - w, 0.0, w)

    va = dot_ab_bp * dot_ac_cp - dot_ab_cp * dot_ac_bp
    if va <= 0.0 and (dot_ac_bp - dot_ab_bp) >= 0.0 and (dot_ab_cp - dot_ac_cp) >= 0.0:
        w = (dot_ac_bp - dot_ab_bp) / (
            (dot_ac_bp - dot_ab_bp) + (dot_ab_cp - dot_ac_cp)
        )
        return tuple(b[i] + w * (c[i] - b[i]) for i in range(3)), (0.0, 1.0 - w, w)

    denominator = 1.0 / (va + vb + vc)
    v = vb * denominator
    w = vc * denominator
    return (
        tuple(a[i] + ab[i] * v + ac[i] * w for i in range(3)),
        (1.0 - v - w, v, w),
    )


def _aabb_distance_squared(point, a, b, c):
    total = 0.0
    for axis in range(3):
        low = min(a[axis], b[axis], c[axis])
        high = max(a[axis], b[axis], c[axis])
        delta = low - point[axis] if point[axis] < low else point[axis] - high if point[axis] > high else 0.0
        total += delta * delta
    return total


def closest_point_on_surface(surface: TriangleMeshSurface, point_m) -> dict:
    """在网格上查找最近点；这是确定性的 O(面数) 查询。"""
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    point = _vec3(point_m, "point_m")
    best = None
    best_distance_squared = math.inf
    for face_index, face in enumerate(surface.triangles):
        a, b, c = (surface.vertices_m[index] for index in face)
        if _aabb_distance_squared(point, a, b, c) > best_distance_squared:
            continue
        closest, barycentric = _closest_point_triangle(point, a, b, c)
        distance_squared = sum((point[i] - closest[i]) ** 2 for i in range(3))
        if distance_squared < best_distance_squared:
            ab = tuple(b[i] - a[i] for i in range(3))
            ac = tuple(c[i] - a[i] for i in range(3))
            normal = (
                ab[1] * ac[2] - ab[2] * ac[1],
                ab[2] * ac[0] - ab[0] * ac[2],
                ab[0] * ac[1] - ab[1] * ac[0],
            )
            norm = math.sqrt(sum(value * value for value in normal))
            best_distance_squared = distance_squared
            best = {
                "face_index": face_index,
                "point_m": list(closest),
                "distance_m": math.sqrt(distance_squared),
                "barycentric": list(barycentric),
                "normal_xyz": [value / norm for value in normal],
            }
    return best


def _triangle_barycentric(point, a, b, c):
    """在非退化三角形平面内计算点的重心坐标。"""
    v0 = tuple(b[i] - a[i] for i in range(3))
    v1 = tuple(c[i] - a[i] for i in range(3))
    v2 = tuple(point[i] - a[i] for i in range(3))
    d00 = sum(v0[i] * v0[i] for i in range(3))
    d01 = sum(v0[i] * v1[i] for i in range(3))
    d11 = sum(v1[i] * v1[i] for i in range(3))
    d20 = sum(v2[i] * v0[i] for i in range(3))
    d21 = sum(v2[i] * v1[i] for i in range(3))
    denominator = d00 * d11 - d01 * d01
    if denominator <= 0.0:
        return None
    second = (d11 * d20 - d01 * d21) / denominator
    third = (d00 * d21 - d01 * d20) / denominator
    return 1.0 - second - third, second, third


def _coplanar_segment_triangle_hit(start, end, a, b, c, normal):
    """将共面问题投影到主平面，以半平面裁剪求线段首次接触。"""
    drop_axis = max(range(3), key=lambda axis: abs(normal[axis]))
    axes = tuple(axis for axis in range(3) if axis != drop_axis)

    def orient2(left, right, point):
        return (
            (right[axes[0]] - left[axes[0]]) * (point[axes[1]] - left[axes[1]])
            - (right[axes[1]] - left[axes[1]]) * (point[axes[0]] - left[axes[0]])
        )

    area = orient2(a, b, c)
    if area == 0.0:
        return None
    orientation = 1.0 if area > 0.0 else -1.0
    scale = max(
        math.sqrt(sum((end[i] - start[i]) ** 2 for i in range(3))),
        *(math.sqrt(sum((right[i] - left[i]) ** 2 for i in range(3)))
          for left, right in ((a, b), (b, c), (c, a))),
        1e-12,
    )
    tolerance = 1e-12 * scale * scale
    lower, upper = 0.0, 1.0
    direction = tuple(end[i] - start[i] for i in range(3))
    for left, right in ((a, b), (b, c), (c, a)):
        at_start = orientation * orient2(left, right, start)
        at_end = orientation * orient2(left, right, end)
        delta = at_end - at_start
        if abs(delta) <= tolerance:
            if at_start < -tolerance:
                return None
            continue
        crossing = (-tolerance - at_start) / delta
        if delta > 0.0:
            lower = max(lower, crossing)
        else:
            upper = min(upper, crossing)
        if lower > upper:
            return None

    fraction = min(1.0, max(0.0, lower))
    point = tuple(start[i] + fraction * direction[i] for i in range(3))
    barycentric = _triangle_barycentric(point, a, b, c)
    if barycentric is None or min(barycentric) < -1e-9:
        return None
    return fraction, barycentric


def _segment_triangle_hit(start, end, a, b, c):
    """检测线段与三角形接触，包含共面线段；返回首次接触比例和重心坐标。"""
    direction = tuple(end[i] - start[i] for i in range(3))
    edge1 = tuple(b[i] - a[i] for i in range(3))
    edge2 = tuple(c[i] - a[i] for i in range(3))
    normal = (
        edge1[1] * edge2[2] - edge1[2] * edge2[1],
        edge1[2] * edge2[0] - edge1[0] * edge2[2],
        edge1[0] * edge2[1] - edge1[1] * edge2[0],
    )
    normal_length = math.sqrt(sum(value * value for value in normal))
    edge_scale = max(
        math.sqrt(sum(value * value for value in edge1)),
        math.sqrt(sum(value * value for value in edge2)),
        math.sqrt(sum((c[i] - b[i]) ** 2 for i in range(3))),
        math.sqrt(sum(value * value for value in direction)),
        1e-12,
    )
    plane_tolerance = 1e-12 * normal_length * edge_scale
    start_distance = sum((start[i] - a[i]) * normal[i] for i in range(3))
    end_distance = sum((end[i] - a[i]) * normal[i] for i in range(3))

    if abs(start_distance) <= plane_tolerance and abs(end_distance) <= plane_tolerance:
        return _coplanar_segment_triangle_hit(start, end, a, b, c, normal)
    if (
        (start_distance > plane_tolerance and end_distance > plane_tolerance)
        or (start_distance < -plane_tolerance and end_distance < -plane_tolerance)
    ):
        return None
    denominator = start_distance - end_distance
    if denominator == 0.0:
        return None
    fraction = start_distance / denominator
    if fraction < -1e-10 or fraction > 1.0 + 1e-10:
        return None
    fraction = min(1.0, max(0.0, fraction))
    point = tuple(start[i] + fraction * direction[i] for i in range(3))
    barycentric = _triangle_barycentric(point, a, b, c)
    if barycentric is None or min(barycentric) < -1e-10 or max(barycentric) > 1.0 + 1e-10:
        return None
    return fraction, barycentric


def segment_surface_intersection(surface: TriangleMeshSurface, start_m, end_m) -> dict | None:
    """返回第一个线段/三角形命中结果；没有命中时返回 None。"""
    if not isinstance(surface, TriangleMeshSurface):
        raise SurfaceGeometryError("surface must be a validated TriangleMeshSurface")
    start = _vec3(start_m, "start_m")
    end = _vec3(end_m, "end_m")
    if sum((end[i] - start[i]) ** 2 for i in range(3)) <= 1e-24:
        raise SurfaceGeometryError("segment endpoints must be different")
    best = None
    for face_index, face in enumerate(surface.triangles):
        a, b, c = (surface.vertices_m[index] for index in face)
        hit = _segment_triangle_hit(start, end, a, b, c)
        if hit is not None and (best is None or hit[0] < best["fraction"]):
            fraction, barycentric = hit
            point = [start[i] + fraction * (end[i] - start[i]) for i in range(3)]
            best = {
                "face_index": face_index,
                "fraction": fraction,
                "point_m": point,
                "barycentric": list(barycentric),
            }
    return best
