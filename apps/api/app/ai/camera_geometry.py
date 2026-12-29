"""相机标定数据校验与坐标几何；不执行图像识别或真实标定。"""
import math
from datetime import datetime, timedelta, timezone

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


def _undistort_normalized_pixel(x_distorted, y_distorted, *, distortion_model, distortion_coefficients):
    """Invert Brown–Conrady distortion with bounded fixed-point iterations."""
    if distortion_model == "none":
        return x_distorted, y_distorted
    coefficients = distortion_coefficients or []
    k1, k2, p1, p2 = coefficients[:4]
    k3 = coefficients[4] if len(coefficients) == 5 else 0.0
    x, y = x_distorted, y_distorted
    converged = False
    for _ in range(30):
        r2 = x * x + y * y
        radial = 1.0 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2
        if not math.isfinite(radial) or abs(radial) < 1e-9:
            raise CameraGeometryError("Camera distortion inversion is numerically unstable")
        tangential_x = 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
        tangential_y = p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
        next_x = (x_distorted - tangential_x) / radial
        next_y = (y_distorted - tangential_y) / radial
        if not math.isfinite(next_x) or not math.isfinite(next_y) or abs(next_x) > 1e4 or abs(next_y) > 1e4:
            raise CameraGeometryError("Camera distortion inversion diverged")
        delta = max(abs(next_x - x), abs(next_y - y))
        x, y = next_x, next_y
        if delta < 1e-12:
            converged = True
            break
    if not converged:
        raise CameraGeometryError("Camera distortion inversion did not converge")
    return x, y


def _solve_three_by_three(matrix, vector):
    """Solve a bounded 3x3 linear system using pivoted Gaussian elimination."""
    augmented = [list(matrix[row]) + [vector[row]] for row in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            raise CameraGeometryError("Camera rays do not provide a stable 3D intersection")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        scale = augmented[column][column]
        augmented[column] = [value / scale for value in augmented[column]]
        for row in range(3):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [
                augmented[row][index] - factor * augmented[column][index]
                for index in range(4)
            ]
    result = [augmented[index][3] for index in range(3)]
    if any(not math.isfinite(value) or abs(value) > 1e6 for value in result):
        raise CameraGeometryError("Triangulated world position is outside permitted bounds")
    return result


def triangulate_camera_observations(
    observations, *, max_reprojection_error_px=3.0, min_parallax_angle_deg=1.0,
):
    """Estimate one 3D point from matched calibrated camera pixels.

    Calibration is only geometry-validated, not physically certified. This
    function returns an unverified estimate and never mutates world state.
    """
    if not isinstance(observations, list) or not 2 <= len(observations) <= 8:
        raise CameraGeometryError("Triangulation requires observations from 2 to 8 cameras")
    max_error = _number(max_reprojection_error_px, "max_reprojection_error_px")
    min_parallax = _number(min_parallax_angle_deg, "min_parallax_angle_deg")
    if not 0 < max_error <= 20 or not 0.1 <= min_parallax <= 30:
        raise CameraGeometryError("Triangulation quality thresholds are outside permitted bounds")

    rays = []
    normalized_observations = []
    source_ids = set()
    for index, item in enumerate(observations):
        if not isinstance(item, dict):
            raise CameraGeometryError(f"Observation {index} must be an object")
        source_id = item.get("source_id")
        if not isinstance(source_id, str) or not source_id.strip() or source_id.strip() in source_ids:
            raise CameraGeometryError("Triangulation source IDs must be unique non-empty strings")
        source_ids.add(source_id.strip())
        calibration = item.get("calibration")
        pixel = item.get("observed_pixel")
        if not isinstance(calibration, dict) or not isinstance(pixel, dict) or set(pixel) != {"u", "v"}:
            raise CameraGeometryError(f"Observation {index} requires calibration and a u/v pixel")
        validated = validate_camera_calibration(
            image_width=calibration.get("image_width"),
            image_height=calibration.get("image_height"),
            intrinsics=calibration.get("intrinsics"),
            camera_to_world=calibration.get("camera_to_world"),
            distortion_model=calibration.get("distortion_model", "none"),
            distortion_coefficients=calibration.get("distortion_coefficients"),
        )
        u = _number(pixel["u"], f"observations[{index}].observed_pixel.u")
        v = _number(pixel["v"], f"observations[{index}].observed_pixel.v")
        if not 0 <= u < calibration["image_width"] or not 0 <= v < calibration["image_height"]:
            raise CameraGeometryError(f"Observation {index} pixel is outside the calibrated image")
        intrinsics = validated["intrinsics"]
        xd = (u - intrinsics["cx"]) / intrinsics["fx"]
        yd = (v - intrinsics["cy"]) / intrinsics["fy"]
        x, y = _undistort_normalized_pixel(
            xd, yd, distortion_model=validated["distortion_model"],
            distortion_coefficients=validated["distortion_coefficients"],
        )
        direction_camera = [x, y, 1.0]
        norm = math.sqrt(sum(value * value for value in direction_camera))
        direction_camera = [value / norm for value in direction_camera]
        transform = validated["camera_to_world"]
        direction_world = [
            sum(transform[row][column] * direction_camera[column] for column in range(3))
            for row in range(3)
        ]
        direction_norm = math.sqrt(sum(value * value for value in direction_world))
        direction_world = [value / direction_norm for value in direction_world]
        origin = [transform[row][3] for row in range(3)]
        rays.append((origin, direction_world))
        normalized_observations.append({
            "source_id": source_id.strip(),
            "observed_pixel": {"u": u, "v": v},
            "calibration": validated,
        })

    max_parallax = 0.0
    for left in range(len(rays)):
        for right in range(left + 1, len(rays)):
            dot = abs(sum(rays[left][1][axis] * rays[right][1][axis] for axis in range(3)))
            angle = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
            max_parallax = max(max_parallax, angle)
    if max_parallax < min_parallax:
        raise CameraGeometryError(
            f"Camera ray parallax {max_parallax:.6f} degrees is below the {min_parallax:.6f} degree minimum"
        )

    normal = [[0.0] * 3 for _ in range(3)]
    rhs = [0.0] * 3
    for origin, direction in rays:
        projector = [
            [(1.0 if row == column else 0.0) - direction[row] * direction[column] for column in range(3)]
            for row in range(3)
        ]
        for row in range(3):
            rhs[row] += sum(projector[row][column] * origin[column] for column in range(3))
            for column in range(3):
                normal[row][column] += projector[row][column]
    point = _solve_three_by_three(normal, rhs)
    world_point = {"x": point[0], "y": point[1], "z": point[2]}

    per_camera = []
    errors = []
    for item in normalized_observations:
        calibration = item["calibration"]
        camera_point = transform_world_point_to_camera(world_point, calibration["camera_to_world"])
        projected = project_camera_point_to_pixel(
            camera_point, intrinsics=calibration["intrinsics"],
            distortion_model=calibration["distortion_model"],
            distortion_coefficients=calibration["distortion_coefficients"],
        )
        observed = item["observed_pixel"]
        error = math.hypot(projected["u"] - observed["u"], projected["v"] - observed["v"])
        errors.append(error)
        per_camera.append({
            "source_id": item["source_id"],
            "observed_pixel": observed,
            "reprojected_pixel": {"u": projected["u"], "v": projected["v"]},
            "depth_m": projected["depth"],
            "reprojection_error_px": error,
        })
    maximum_error = max(errors)
    if not math.isfinite(maximum_error) or maximum_error > max_error:
        raise CameraGeometryError(
            f"Triangulation reprojection error {maximum_error:.6f} px exceeds {max_error:.6f} px"
        )
    return {
        "position_m": world_point,
        "camera_count": len(rays),
        "max_parallax_angle_deg": max_parallax,
        "mean_reprojection_error_px": sum(errors) / len(errors),
        "max_reprojection_error_px": maximum_error,
        "per_camera": per_camera,
        "triangulation_method": "closest_point_between_calibrated_camera_rays",
        "physical_calibration_verified": False,
        "world_state_updated": False,
    }



def select_synchronized_pose_landmark_bundle(
    frames, camera_states, *, landmark_id, now,
    max_time_skew_ms=20.0, min_visibility=0.35,
    max_clock_sync_age_seconds=60.0,
):
    """Select the newest same-slot, same-landmark observations from distinct cameras.

    Only browser frame capture timestamps are eligible for geometric fusion.
    Presentation/processing timestamps remain useful for display and diagnostics,
    but are not silently promoted to capture-time evidence.
    """
    if not isinstance(frames, list) or not isinstance(camera_states, dict):
        raise CameraGeometryError("frames and camera_states must be a list and object")
    if not isinstance(landmark_id, str) or not landmark_id.strip() or len(landmark_id) > 128:
        raise CameraGeometryError("landmark_id must be a non-empty bounded string")
    skew_limit = _number(max_time_skew_ms, "max_time_skew_ms")
    sync_ttl = _number(max_clock_sync_age_seconds, "max_clock_sync_age_seconds")
    visibility_limit = _number(min_visibility, "min_visibility")
    if not 0 < skew_limit <= 100 or not 0 < sync_ttl <= 300 or not 0 <= visibility_limit <= 1:
        raise CameraGeometryError("Pose bundle thresholds are outside permitted bounds")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise CameraGeometryError("now must be timezone-aware")

    slots = {}
    rejected = {"unsupported_timestamp_basis": 0, "missing_camera_state": 0,
                "invalid_or_stale_clock": 0, "missing_or_stale_calibration": 0,
                "landmark_not_visible": 0}
    for frame in frames:
        if not isinstance(frame, dict) or not isinstance(frame.get("payload"), dict):
            continue
        payload = frame["payload"]
        if payload.get("schema") != "my-digital-life.pose-landmarks-2d.v1":
            continue
        source_id = payload.get("source_id")
        slot = payload.get("capture_slot_ms")
        sequence = payload.get("frame_sequence")
        if not isinstance(source_id, str) or not source_id.strip():
            continue
        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
            continue
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            continue
        if payload.get("frame_timestamp_basis") != "video_frame_capture_time":
            rejected["unsupported_timestamp_basis"] += 1
            continue
        state = camera_states.get(source_id)
        if not isinstance(state, dict):
            rejected["missing_camera_state"] += 1
            continue
        sync_id = payload.get("clock_sync_id")
        if not sync_id or sync_id != state.get("clock_sync_id") or state.get("is_online") is not True:
            rejected["invalid_or_stale_clock"] += 1
            continue
        try:
            offset = _number(state.get("offset_ms"), "camera clock offset")
            round_trip = _number(state.get("round_trip_ms"), "camera round-trip time")
            if round_trip < 0 or round_trip > 2000:
                raise CameraGeometryError("Camera round-trip time is outside bounds")
            synced_at = state.get("synced_at")
            if not isinstance(synced_at, datetime):
                raise CameraGeometryError("Camera clock sync time is invalid")
            if synced_at.tzinfo is None or synced_at.utcoffset() is None:
                synced_at = synced_at.replace(tzinfo=timezone.utc)
            sync_age = (now.astimezone(timezone.utc) - synced_at.astimezone(timezone.utc)).total_seconds()
            if sync_age < -5 or sync_age > sync_ttl:
                raise CameraGeometryError("Camera clock synchronization is stale")
            source_clock_timestamp = payload.get("source_clock_observed_at")
            if not isinstance(source_clock_timestamp, str):
                raise CameraGeometryError("Source frame timestamp must be an ISO datetime string")
            raw_time = datetime.fromisoformat(source_clock_timestamp.replace("Z", "+00:00"))
            if raw_time.tzinfo is None or raw_time.utcoffset() is None:
                raise CameraGeometryError("Source frame timestamp must include a timezone")
            aligned_time = raw_time.astimezone(timezone.utc) + timedelta(milliseconds=offset)
            current_time = now.astimezone(timezone.utc)
            frame_age_seconds = (current_time - aligned_time).total_seconds()
            slot_start = datetime.fromtimestamp(slot / 1000.0, tz=timezone.utc)
            if frame_age_seconds < -60 or frame_age_seconds > 300:
                raise CameraGeometryError("Pose frame timestamp is outside the accepted freshness window")
            if not 0 <= (aligned_time - slot_start).total_seconds() < 0.5:
                raise CameraGeometryError("Pose capture slot does not match the aligned frame timestamp")
        except (KeyError, TypeError, ValueError, OverflowError):
            rejected["invalid_or_stale_clock"] += 1
            continue
        calibration = state.get("calibration")
        calibration_updated_at = state.get("calibration_updated_at")
        created_at = frame.get("created_at")
        if not isinstance(calibration, dict) or not isinstance(created_at, datetime):
            rejected["missing_or_stale_calibration"] += 1
            continue
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if calibration_updated_at is not None:
            if not isinstance(calibration_updated_at, datetime):
                rejected["missing_or_stale_calibration"] += 1
                continue
            if calibration_updated_at.tzinfo is None or calibration_updated_at.utcoffset() is None:
                calibration_updated_at = calibration_updated_at.replace(tzinfo=timezone.utc)
            if created_at.astimezone(timezone.utc) < calibration_updated_at.astimezone(timezone.utc):
                rejected["missing_or_stale_calibration"] += 1
                continue
        try:
            calibration_width = calibration.get("image_width")
            calibration_height = calibration.get("image_height")
            frame_width = payload.get("image_width")
            frame_height = payload.get("image_height")
            if (
                isinstance(frame_width, bool) or isinstance(frame_height, bool)
                or frame_width != calibration_width or frame_height != calibration_height
            ):
                raise CameraGeometryError("Pose frame dimensions do not match the active camera calibration")
            calibration = validate_camera_calibration(
                image_width=calibration_width,
                image_height=calibration_height,
                intrinsics=calibration.get("intrinsics"),
                camera_to_world=calibration.get("camera_to_world"),
                distortion_model=calibration.get("distortion_model", "none"),
                distortion_coefficients=calibration.get("distortion_coefficients"),
            )
            calibration["image_width"] = calibration_width
            calibration["image_height"] = calibration_height
        except (CameraGeometryError, TypeError):
            rejected["missing_or_stale_calibration"] += 1
            continue
        landmarks = payload.get("landmarks")
        if not isinstance(landmarks, list):
            rejected["landmark_not_visible"] += 1
            continue
        point = next((item for item in landmarks if isinstance(item, dict) and item.get("key") == landmark_id.strip()), None)
        if point is None:
            rejected["landmark_not_visible"] += 1
            continue
        try:
            u = _number(point.get("x_px"), "landmark.x_px")
            v = _number(point.get("y_px"), "landmark.y_px")
            visibility = _number(point.get("visibility"), "landmark.visibility")
            if not 0 <= visibility <= 1 or visibility < visibility_limit:
                raise CameraGeometryError("Landmark visibility is below threshold")
            if not 0 <= u < calibration["image_width"] or not 0 <= v < calibration["image_height"]:
                raise CameraGeometryError("Landmark pixel is outside calibrated image bounds")
        except (CameraGeometryError, TypeError):
            rejected["landmark_not_visible"] += 1
            continue
        slot_frames = slots.setdefault(slot, {})
        candidate = {
            "source_id": source_id.strip(), "frame_sequence": sequence,
            "observed_pixel": {"u": u, "v": v}, "aligned_observed_at": aligned_time,
            "clock_sync_id": sync_id, "clock_offset_ms": offset,
            "round_trip_ms": round_trip, "clock_sync_age_seconds": sync_age,
            "calibration": calibration, "calibration_revision": state.get("calibration_revision"),
            "visibility": visibility, "timestamp_basis": payload["frame_timestamp_basis"],
        }
        previous = slot_frames.get(source_id)
        if previous is None or sequence > previous["frame_sequence"]:
            slot_frames[source_id] = candidate

    if not slots:
        return {"status": "not_ready", "reason": "no_eligible_same_slot_frames",
                "landmark_id": landmark_id.strip(), "candidate_count": 0, "rejected": rejected}
    eligible_slots = [slot for slot, cameras in slots.items() if len(cameras) >= 2]
    if not eligible_slots:
        newest_slot = max(slots)
        return {"status": "not_ready", "reason": "fewer_than_two_calibrated_camera_sources",
                "landmark_id": landmark_id.strip(), "capture_slot_ms": newest_slot,
                "candidate_count": len(slots[newest_slot]), "rejected": rejected}
    newest_slot = max(eligible_slots)
    selected = list(slots[newest_slot].values())
    times = [item["aligned_observed_at"] for item in selected]
    observed_skew = (max(times) - min(times)).total_seconds() * 1000.0
    round_trips = [item["round_trip_ms"] for item in selected]
    uncertainty = max(
        (round_trips[left] + round_trips[right]) / 2.0
        for left in range(len(round_trips)) for right in range(left + 1, len(round_trips))
    )
    conservative_skew = observed_skew + uncertainty
    selected.sort(key=lambda item: item["source_id"])
    ready = conservative_skew <= skew_limit
    return {
        "status": "ready" if ready else "not_ready",
        "reason": None if ready else "conservative_frame_time_skew_exceeds_limit",
        "landmark_id": landmark_id.strip(), "capture_slot_ms": newest_slot,
        "observations": selected, "camera_count": len(selected),
        "aligned_frame_time_skew_ms": observed_skew,
        "clock_uncertainty_bound_ms": uncertainty,
        "conservative_frame_time_skew_ms": conservative_skew,
        "max_allowed_time_skew_ms": skew_limit,
        "rejected": rejected,
        "physical_calibration_verified": False,
        "triangulation_performed": False,
    }



def triangulate_synchronized_pose_skeleton(
    frames, camera_states, *, landmark_ids, now,
    min_landmarks=4, max_time_skew_ms=20.0, min_visibility=0.35,
):
    """Triangulate a partial 3D pose from one shared capture slot.

    Each landmark is triangulated independently, but every returned point
    belongs to the same 500ms capture slot. Results remain unverified and
    never mutate world state.
    """
    if not isinstance(landmark_ids, list) or not 1 <= len(landmark_ids) <= 32:
        raise CameraGeometryError("landmark_ids must contain 1 to 32 entries")
    if any(not isinstance(item, str) or not item.strip() or len(item) > 128 for item in landmark_ids):
        raise CameraGeometryError("landmark_ids must contain non-empty bounded strings")
    normalized_ids = [item.strip() for item in landmark_ids]
    if len(set(normalized_ids)) != len(normalized_ids):
        raise CameraGeometryError("landmark_ids must be unique")
    if isinstance(min_landmarks, bool) or not isinstance(min_landmarks, int) or not 1 <= min_landmarks <= len(normalized_ids):
        raise CameraGeometryError("min_landmarks must be between 1 and the number of requested landmarks")
    slots = sorted({
        frame["payload"]["capture_slot_ms"]
        for frame in frames
        if isinstance(frame, dict)
        and isinstance(frame.get("payload"), dict)
        and isinstance(frame["payload"].get("capture_slot_ms"), int)
        and not isinstance(frame["payload"].get("capture_slot_ms"), bool)
    }, reverse=True)
    latest_attempt = None
    for slot in slots:
        slot_frames = [
            frame for frame in frames
            if isinstance(frame, dict)
            and isinstance(frame.get("payload"), dict)
            and frame["payload"].get("capture_slot_ms") == slot
        ]
        triangulated = {}
        rejected = {}
        conservative_skews = []
        source_sets = {}
        for landmark_id in normalized_ids:
            bundle = select_synchronized_pose_landmark_bundle(
                slot_frames, camera_states, landmark_id=landmark_id, now=now,
                max_time_skew_ms=max_time_skew_ms, min_visibility=min_visibility,
            )
            if bundle.get("status") != "ready":
                rejected[landmark_id] = bundle.get("reason", "not_ready")
                continue
            try:
                estimate = triangulate_camera_observations([
                    {key: item[key] for key in ("source_id", "observed_pixel", "calibration")}
                    for item in bundle["observations"]
                ])
            except CameraGeometryError as exc:
                rejected[landmark_id] = "triangulation_quality_gate_rejected"
                continue
            triangulated[landmark_id] = {
                "position_m": estimate["position_m"],
                "camera_count": estimate["camera_count"],
                "source_ids": [item["source_id"] for item in bundle["observations"]],
                "mean_reprojection_error_px": estimate["mean_reprojection_error_px"],
                "max_reprojection_error_px": estimate["max_reprojection_error_px"],
                "max_parallax_angle_deg": estimate["max_parallax_angle_deg"],
            }
            conservative_skews.append(bundle["conservative_frame_time_skew_ms"])
            source_sets[landmark_id] = triangulated[landmark_id]["source_ids"]
        latest_attempt = {
            "capture_slot_ms": slot, "landmark_count": len(triangulated),
            "requested_landmark_count": len(normalized_ids),
            "rejected_landmarks": rejected,
        }
        if len(triangulated) >= min_landmarks:
            return {
                "status": "estimated_unverified",
                "capture_slot_ms": slot,
                "landmarks": triangulated,
                "landmark_count": len(triangulated),
                "requested_landmark_count": len(normalized_ids),
                "minimum_landmarks_required": min_landmarks,
                "max_conservative_frame_time_skew_ms": max(conservative_skews) if conservative_skews else None,
                "camera_source_sets": source_sets,
                "rejected_landmarks": rejected,
                "triangulation_performed": True,
                "physical_calibration_verified": False,
                "world_state_updated": False,
            }
    return {
        "status": "not_ready",
        "reason": "insufficient_triangulated_landmarks_in_one_capture_slot",
        **(latest_attempt or {"capture_slot_ms": None, "landmark_count": 0,
                              "requested_landmark_count": len(normalized_ids),
                              "rejected_landmarks": {}}),
        "minimum_landmarks_required": min_landmarks,
        "triangulation_performed": False,
        "physical_calibration_verified": False,
        "world_state_updated": False,
    }
