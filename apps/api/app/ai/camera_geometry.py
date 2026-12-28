"""相机标定数据校验与坐标几何；不执行图像识别或真实标定。"""
import math

class CameraGeometryError(ValueError):
    """相机标定或坐标变换不满足有限数值和几何约束。"""

def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise CameraGeometryError(f"{label} must be a finite number")
    return float(value)

def validate_camera_calibration(*, image_width, image_height, intrinsics, camera_to_world, distortion_model="none", distortion_coefficients=None):
    if isinstance(image_width, bool) or not isinstance(image_width, int) or not 1 <= image_width <= 16384:
        raise CameraGeometryError("image_width must be an integer from 1 to 16384")
    if isinstance(image_height, bool) or not isinstance(image_height, int) or not 1 <= image_height <= 16384:
        raise CameraGeometryError("image_height must be an integer from 1 to 16384")
    if not isinstance(intrinsics, dict) or set(intrinsics) != {"fx", "fy", "cx", "cy"}:
        raise CameraGeometryError("intrinsics must contain exactly fx, fy, cx and cy")
    k = {key: _number(intrinsics[key], f"intrinsics.{key}") for key in ("fx", "fy", "cx", "cy")}
    if k["fx"] <= 0 or k["fy"] <= 0:
        raise CameraGeometryError("Focal lengths fx and fy must be positive")
    if not -image_width <= k["cx"] <= 2 * image_width or not -image_height <= k["cy"] <= 2 * image_height:
        raise CameraGeometryError("Principal point is outside the permitted image bounds")
    if not isinstance(camera_to_world, list) or len(camera_to_world) != 4 or any(not isinstance(row, list) or len(row) != 4 for row in camera_to_world):
        raise CameraGeometryError("camera_to_world must be a 4x4 matrix")
    matrix = [[_number(v, "camera_to_world") for v in row] for row in camera_to_world]
    r = [row[:3] for row in matrix[:3]]
    for i in range(3):
        for j in range(3):
            dot = sum(r[i][q] * r[j][q] for q in range(3))
            if abs(dot - (1.0 if i == j else 0.0)) > 1e-3:
                raise CameraGeometryError("camera_to_world rotation must be orthonormal")
    det = r[0][0]*(r[1][1]*r[2][2]-r[1][2]*r[2][1])-r[0][1]*(r[1][0]*r[2][2]-r[1][2]*r[2][0])+r[0][2]*(r[1][0]*r[2][1]-r[1][1]*r[2][0])
    if abs(det - 1.0) > 1e-3:
        raise CameraGeometryError("camera_to_world rotation must be right-handed with determinant +1")
    if any(abs(matrix[i][3]) > 1e6 for i in range(3)):
        raise CameraGeometryError("camera_to_world translation exceeds permitted bounds")
    if any(abs(matrix[3][i]-v)>1e-6 for i,v in enumerate((0.0,0.0,0.0,1.0))):
        raise CameraGeometryError("camera_to_world last row must be [0, 0, 0, 1]")
    if distortion_model not in {"none", "brown_conrady"}:
        raise CameraGeometryError("Unsupported distortion model")
    coeffs = distortion_coefficients or []
    if not isinstance(coeffs, list):
        raise CameraGeometryError("distortion_coefficients must be a list")
    coeffs = [_number(v, "distortion coefficient") for v in coeffs]
    if (distortion_model == "none" and coeffs) or (distortion_model == "brown_conrady" and len(coeffs) not in {4,5}):
        raise CameraGeometryError("Distortion coefficients do not match the selected model")
    if any(abs(v)>10 for v in coeffs):
        raise CameraGeometryError("Distortion coefficient exceeds permitted bounds")
    return {"intrinsics":k,"camera_to_world":matrix,"distortion_model":distortion_model,"distortion_coefficients":coeffs}

def transform_camera_point_to_world(point_camera, camera_to_world):
    if not isinstance(point_camera, dict) or set(point_camera)!={"x","y","z"}:
        raise CameraGeometryError("point_camera must contain exactly x, y and z")
    p=[_number(point_camera[k],f"point_camera.{k}") for k in ("x","y","z")]
    if p[2]<=0 or any(abs(v)>1e6 for v in p):
        raise CameraGeometryError("Camera-space point must be bounded and have positive depth")
    matrix=validate_camera_calibration(image_width=1,image_height=1,intrinsics={"fx":1,"fy":1,"cx":0,"cy":0},camera_to_world=camera_to_world)["camera_to_world"]
    return {axis:sum(matrix[i][j]*p[j] for j in range(3))+matrix[i][3] for i,axis in enumerate(("x","y","z"))}

def project_camera_point_to_pixel(point_camera, *, intrinsics, distortion_model="none", distortion_coefficients=None):
    if not isinstance(point_camera,dict) or set(point_camera)!={"x","y","z"}:
        raise CameraGeometryError("point_camera must contain exactly x, y and z")
    x,y,z=(_number(point_camera[k],f"point_camera.{k}") for k in ("x","y","z"))
    if z<=0:
        raise CameraGeometryError("Camera-space point depth z must be positive")
    data=validate_camera_calibration(image_width=16384,image_height=16384,intrinsics=intrinsics,camera_to_world=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]],distortion_model=distortion_model,distortion_coefficients=distortion_coefficients)
    xn,yn=x/z,y/z
    if distortion_model=="brown_conrady":
        k1,k2,p1,p2=data["distortion_coefficients"][:4]
        k3=data["distortion_coefficients"][4] if len(data["distortion_coefficients"])==5 else 0.0
        r2=xn*xn+yn*yn
        radial=1+k1*r2+k2*r2*r2+k3*r2*r2*r2
        xd=xn*radial+2*p1*xn*yn+p2*(r2+2*xn*xn)
        yd=yn*radial+p1*(r2+2*yn*yn)+2*p2*xn*yn
    else:
        xd,yd=xn,yn
    k=data["intrinsics"]
    u,v=k["fx"]*xd+k["cx"],k["fy"]*yd+k["cy"]
    if not math.isfinite(u) or not math.isfinite(v):
        raise CameraGeometryError("Projected pixel coordinates are not finite")
    return {"u":u,"v":v,"depth":z}


def transform_world_point_to_camera(point_world, camera_to_world):
    """Apply the inverse rigid transform to express a world point in camera coordinates."""
    if not isinstance(point_world, dict) or set(point_world) != {"x", "y", "z"}:
        raise CameraGeometryError("point_world must contain exactly x, y and z")
    p = [_number(point_world[k], f"point_world.{k}") for k in ("x", "y", "z")]
    if any(abs(v) > 1e6 for v in p):
        raise CameraGeometryError("World-space point exceeds permitted bounds")
    matrix = validate_camera_calibration(
        image_width=1, image_height=1,
        intrinsics={"fx": 1, "fy": 1, "cx": 0, "cy": 0},
        camera_to_world=camera_to_world,
    )["camera_to_world"]
    translated = [p[i] - matrix[i][3] for i in range(3)]
    # For a rigid transform, inverse(R) equals transpose(R).
    camera = [sum(matrix[j][i] * translated[j] for j in range(3)) for i in range(3)]
    if camera[2] <= 0:
        raise CameraGeometryError("World point is behind the camera")
    return {axis: camera[i] for i, axis in enumerate(("x", "y", "z"))}


def project_world_point_to_camera_pixel(
    point_world, *, intrinsics, camera_to_world,
    distortion_model="none", distortion_coefficients=None,
):
    point_camera = transform_world_point_to_camera(point_world, camera_to_world)
    return project_camera_point_to_pixel(
        point_camera, intrinsics=intrinsics,
        distortion_model=distortion_model,
        distortion_coefficients=distortion_coefficients,
    )


def evaluate_reprojection_quality(
    *, samples, intrinsics, camera_to_world,
    distortion_model="none", distortion_coefficients=None,
    max_rmse_px=2.0, max_p95_px=4.0,
):
    """Compare projected known world points with independently observed image points."""
    max_rmse = _number(max_rmse_px, "max_rmse_px")
    max_p95 = _number(max_p95_px, "max_p95_px")
    if not 0 < max_rmse <= 50 or not 0 < max_p95 <= 100:
        raise CameraGeometryError("Reprojection thresholds are outside permitted bounds")
    if not isinstance(samples, list) or not 4 <= len(samples) <= 500:
        raise CameraGeometryError("At least 4 and at most 500 reference samples are required")
    errors = []
    for index, sample in enumerate(samples):
        if not isinstance(sample, dict) or set(sample) != {"world_point", "observed_pixel"}:
            raise CameraGeometryError(f"sample {index} must contain exactly world_point and observed_pixel")
        observed = sample["observed_pixel"]
        if not isinstance(observed, dict) or set(observed) != {"u", "v"}:
            raise CameraGeometryError(f"sample {index} observed_pixel must contain exactly u and v")
        observed_u = _number(observed["u"], f"samples[{index}].observed_pixel.u")
        observed_v = _number(observed["v"], f"samples[{index}].observed_pixel.v")
        projected = project_world_point_to_camera_pixel(
            sample["world_point"], intrinsics=intrinsics,
            camera_to_world=camera_to_world,
            distortion_model=distortion_model,
            distortion_coefficients=distortion_coefficients,
        )
        error = math.hypot(projected["u"] - observed_u, projected["v"] - observed_v)
        if not math.isfinite(error):
            raise CameraGeometryError(f"sample {index} reprojection error is not finite")
        errors.append(error)
    ordered = sorted(errors)
    count = len(errors)
    rmse = math.sqrt(sum(error * error for error in errors) / count)
    median = (ordered[(count - 1) // 2] + ordered[count // 2]) / 2
    p95 = ordered[max(0, math.ceil(0.95 * count) - 1)]
    maximum = ordered[-1]
    inliers = sum(error <= max_rmse for error in errors)
    passed = rmse <= max_rmse and p95 <= max_p95
    return {
        "sample_count": count,
        "rmse_px": rmse,
        "median_error_px": median,
        "p95_error_px": p95,
        "max_error_px": maximum,
        "inlier_threshold_px": max_rmse,
        "inlier_count": inliers,
        "inlier_ratio": inliers / count,
        "max_rmse_threshold_px": max_rmse,
        "max_p95_threshold_px": max_p95,
        "quality_status": "pass" if passed else "fail",
        "quality_scope": "external_reference_reprojection_check",
        "physical_calibration_verified": False,
    }
