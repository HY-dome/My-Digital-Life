import pytest
from datetime import datetime
from app.ai.camera_geometry import CameraGeometryError, project_camera_point_to_pixel, transform_camera_point_to_world, validate_camera_calibration

I=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]

def test_calibration_validates_intrinsics_and_transform():
    result=validate_camera_calibration(image_width=1280,image_height=720,intrinsics={"fx":800,"fy":800,"cx":640,"cy":360},camera_to_world=I)
    assert result["intrinsics"]["fx"]==800.0

@pytest.mark.parametrize("matrix",[
    [[1,0,0,0],[0,2,0,0],[0,0,1,0],[0,0,0,1]],
    [[-1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]],
    [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,1,1]],
])
def test_rejects_non_rigid_transform(matrix):
    with pytest.raises(CameraGeometryError):
        validate_camera_calibration(image_width=640,image_height=480,intrinsics={"fx":500,"fy":500,"cx":320,"cy":240},camera_to_world=matrix)

def test_transform_camera_point_to_world():
    matrix=[[1,0,0,10],[0,1,0,-2],[0,0,1,3],[0,0,0,1]]
    assert transform_camera_point_to_world({"x":1,"y":2,"z":4},matrix)=={"x":11.0,"y":0.0,"z":7.0}

def test_projection_with_brown_conrady_distortion():
    result=project_camera_point_to_pixel({"x":1,"y":0,"z":2},intrinsics={"fx":100,"fy":100,"cx":50,"cy":50},distortion_model="brown_conrady",distortion_coefficients=[0.1,0,0,0])
    assert result["u"]==pytest.approx(101.25)
    assert result["v"]==pytest.approx(50.0)

@pytest.mark.parametrize("intrinsics",[
    {"fx":0,"fy":1,"cx":0,"cy":0},
    {"fx":True,"fy":1,"cx":0,"cy":0},
    {"fx":1,"fy":1,"cx":0,"cy":0,"extra":1},
])
def test_rejects_invalid_intrinsics(intrinsics):
    with pytest.raises(CameraGeometryError):
        validate_camera_calibration(image_width=640,image_height=480,intrinsics=intrinsics,camera_to_world=I)


def test_world_point_inverse_transform_and_projection():
    from app.ai.camera_geometry import project_world_point_to_camera_pixel, transform_world_point_to_camera
    matrix=[[1,0,0,1],[0,1,0,2],[0,0,1,3],[0,0,0,1]]
    point={"x":2,"y":4,"z":8}
    assert transform_world_point_to_camera(point,matrix)=={"x":1.0,"y":2.0,"z":5.0}
    projected=project_world_point_to_camera_pixel(point,intrinsics={"fx":100,"fy":100,"cx":50,"cy":50},camera_to_world=matrix)
    assert projected=={"u":70.0,"v":90.0,"depth":5.0}


def test_world_point_behind_camera_is_rejected():
    from app.ai.camera_geometry import transform_world_point_to_camera
    with pytest.raises(CameraGeometryError,match="behind the camera"):
        transform_world_point_to_camera({"x":0,"y":0,"z":-1},I)


def test_reprojection_quality_reports_metrics_and_threshold_status():
    from app.ai.camera_geometry import evaluate_reprojection_quality
    samples=[
        {"world_point":{"x":0,"y":0,"z":5},"observed_pixel":{"u":50,"v":50}},
        {"world_point":{"x":1,"y":0,"z":5},"observed_pixel":{"u":70,"v":50}},
        {"world_point":{"x":0,"y":1,"z":5},"observed_pixel":{"u":50,"v":70}},
        {"world_point":{"x":-1,"y":0,"z":5},"observed_pixel":{"u":30.5,"v":50}},
    ]
    report=evaluate_reprojection_quality(samples=samples,intrinsics={"fx":100,"fy":100,"cx":50,"cy":50},camera_to_world=I)
    assert report["sample_count"]==4
    assert report["rmse_px"]==pytest.approx(0.25)
    assert report["quality_status"]=="pass"
    assert report["physical_calibration_verified"] is False
    failed=evaluate_reprojection_quality(samples=[*samples[:-1],{**samples[-1],"observed_pixel":{"u":40,"v":50}}],intrinsics={"fx":100,"fy":100,"cx":50,"cy":50},camera_to_world=I)
    assert failed["quality_status"]=="fail"


def test_reprojection_quality_rejects_insufficient_and_malformed_samples():
    from app.ai.camera_geometry import evaluate_reprojection_quality
    with pytest.raises(CameraGeometryError,match="At least 4"):
        evaluate_reprojection_quality(samples=[],intrinsics={"fx":100,"fy":100,"cx":50,"cy":50},camera_to_world=I)
    samples=[{"world_point":{"x":0,"y":0,"z":5},"observed_pixel":{"u":50,"v":50}}]*4
    samples[0]["observed_pixel"]["u"]=float("nan")
    with pytest.raises(CameraGeometryError):
        evaluate_reprojection_quality(samples=samples,intrinsics={"fx":100,"fy":100,"cx":50,"cy":50},camera_to_world=I)



def test_triangulation_recovers_world_point_with_brown_conrady_distortion():
    from app.ai.camera_geometry import project_world_point_to_camera_pixel, triangulate_camera_observations

    point = {"x": 0.25, "y": -0.15, "z": 5.0}
    intrinsics = {"fx": 900.0, "fy": 910.0, "cx": 640.0, "cy": 360.0}
    distortion = [0.08, -0.01, 0.001, -0.002, 0.001]
    transforms = [
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
        [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    ]
    observations = []
    for index, transform in enumerate(transforms):
        pixel = project_world_point_to_camera_pixel(
            point, intrinsics=intrinsics, camera_to_world=transform,
            distortion_model="brown_conrady", distortion_coefficients=distortion,
        )
        observations.append({
            "source_id": f"distorted-camera-{index}",
            "observed_pixel": {"u": pixel["u"], "v": pixel["v"]},
            "calibration": {
                "image_width": 1280, "image_height": 720,
                "intrinsics": intrinsics, "camera_to_world": transform,
                "distortion_model": "brown_conrady",
                "distortion_coefficients": distortion,
            },
        })
    result = triangulate_camera_observations(observations)
    assert result["position_m"]["x"] == pytest.approx(point["x"], abs=1e-5)
    assert result["position_m"]["y"] == pytest.approx(point["y"], abs=1e-5)
    assert result["position_m"]["z"] == pytest.approx(point["z"], abs=1e-4)
    assert result["max_reprojection_error_px"] < 1e-5



def _pose_frame(source_id, sequence, slot, observed_at, *, basis="video_frame_capture_time", landmark="nose", visibility=0.99):
    return {
        "created_at": datetime.fromisoformat("2026-12-29T10:00:00+00:00"),
        "payload": {
            "schema": "my-digital-life.pose-landmarks-2d.v1",
            "source_id": source_id, "frame_sequence": sequence,
            "capture_slot_ms": slot, "clock_sync_id": f"sync-{source_id}",
            "source_clock_observed_at": observed_at,
            "image_width": 1280, "image_height": 720,
            "frame_timestamp_basis": basis,
            "landmarks": [{"key": landmark, "x_px": 640.0, "y_px": 360.0, "visibility": visibility}],
        },
    }


def _pose_camera_state(source_id, *, offset=0.0, round_trip=2.0):
    return {
        "is_online": True, "clock_sync_id": f"sync-{source_id}",
        "offset_ms": offset, "round_trip_ms": round_trip,
        "synced_at": datetime.fromisoformat("2026-12-29T10:00:00+00:00"),
        "calibration_revision": 1,
        "calibration_updated_at": datetime.fromisoformat("2026-12-29T09:59:00+00:00"),
        "calibration": {
            "image_width": 1280, "image_height": 720,
            "intrinsics": {"fx": 900, "fy": 900, "cx": 640, "cy": 360},
            "camera_to_world": I,
            "distortion_model": "none", "distortion_coefficients": [],
        },
    }


def test_select_synchronized_pose_landmark_bundle_pairs_same_slot_and_distinct_cameras():
    from app.ai.camera_geometry import select_synchronized_pose_landmark_bundle
    now = datetime.fromisoformat("2026-12-29T10:00:01+00:00")
    frames = [
        _pose_frame("cam-a", 4, 1798538400000, "2026-12-29T10:00:00.000+00:00"),
        _pose_frame("cam-b", 7, 1798538400000, "2026-12-29T10:00:00.001+00:00"),
        _pose_frame("cam-a", 5, 1798538400500, "2026-12-29T10:00:00.500+00:00"),
    ]
    states = {"cam-a": _pose_camera_state("cam-a"), "cam-b": _pose_camera_state("cam-b")}
    result = select_synchronized_pose_landmark_bundle(frames, states, landmark_id="nose", now=now)
    assert result["status"] == "ready"
    assert result["capture_slot_ms"] == 1798538400000
    assert result["camera_count"] == 2
    assert {item["source_id"] for item in result["observations"]} == {"cam-a", "cam-b"}


def test_pose_bundle_rejects_estimated_frame_timestamps_for_geometry():
    from app.ai.camera_geometry import select_synchronized_pose_landmark_bundle
    now = datetime.fromisoformat("2026-12-29T10:00:01+00:00")
    frames = [
        _pose_frame("cam-a", 4, 1798538400000, "2026-12-29T10:00:00+00:00", basis="video_frame_presentation_time_estimate"),
        _pose_frame("cam-b", 7, 1798538400000, "2026-12-29T10:00:00+00:00"),
    ]
    states = {"cam-a": _pose_camera_state("cam-a"), "cam-b": _pose_camera_state("cam-b")}
    result = select_synchronized_pose_landmark_bundle(frames, states, landmark_id="nose", now=now)
    assert result["status"] == "not_ready"
    assert result["reason"] == "fewer_than_two_calibrated_camera_sources"
    assert result["rejected"]["unsupported_timestamp_basis"] == 1


def test_pose_bundle_rejects_stale_calibration_and_low_visibility():
    from app.ai.camera_geometry import select_synchronized_pose_landmark_bundle
    now = datetime.fromisoformat("2026-12-29T10:00:01+00:00")
    frames = [
        _pose_frame("cam-a", 4, 1798538400000, "2026-12-29T10:00:00+00:00"),
        _pose_frame("cam-b", 7, 1798538400000, "2026-12-29T10:00:00+00:00", visibility=0.1),
    ]
    states = {"cam-a": _pose_camera_state("cam-a"), "cam-b": _pose_camera_state("cam-b")}
    states["cam-a"]["calibration_updated_at"] = datetime.fromisoformat("2026-12-29T10:00:00.500+00:00")
    result = select_synchronized_pose_landmark_bundle(frames, states, landmark_id="nose", now=now)
    assert result["status"] == "not_ready"
    assert result["rejected"]["missing_or_stale_calibration"] == 1
    assert result["rejected"]["landmark_not_visible"] == 1


def test_pose_bundle_enforces_clock_uncertainty_not_just_nominal_skew():
    from app.ai.camera_geometry import select_synchronized_pose_landmark_bundle
    now = datetime.fromisoformat("2026-12-29T10:00:01+00:00")
    frames = [
        _pose_frame("cam-a", 4, 1798538400000, "2026-12-29T10:00:00.000+00:00"),
        _pose_frame("cam-b", 7, 1798538400000, "2026-12-29T10:00:00.001+00:00"),
    ]
    states = {"cam-a": _pose_camera_state("cam-a", round_trip=25), "cam-b": _pose_camera_state("cam-b", round_trip=25)}
    result = select_synchronized_pose_landmark_bundle(frames, states, landmark_id="nose", now=now)
    assert result["status"] == "not_ready"
    assert result["conservative_frame_time_skew_ms"] == pytest.approx(26.0)



def test_synchronized_pose_skeleton_triangulates_multiple_landmarks_from_one_slot():
    from app.ai.camera_geometry import project_world_point_to_camera_pixel, triangulate_synchronized_pose_skeleton
    now = datetime.fromisoformat("2026-12-29T10:00:01+00:00")
    slot = 1798538400000
    intrinsics = {"fx": 900.0, "fy": 900.0, "cx": 640.0, "cy": 360.0}
    transforms = [
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
        [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    ]
    points = {
        "nose": {"x": 0.25, "y": -0.15, "z": 5.0},
        "left_shoulder": {"x": -0.2, "y": -0.4, "z": 5.1},
        "right_shoulder": {"x": 0.7, "y": -0.4, "z": 5.1},
        "left_hip": {"x": -0.1, "y": 0.5, "z": 5.0},
        "right_hip": {"x": 0.6, "y": 0.5, "z": 5.0},
    }
    frames = []
    states = {}
    for index, transform in enumerate(transforms):
        source_id = f"cam-{index}"
        states[source_id] = _pose_camera_state(source_id)
        landmarks = []
        for landmark_id, point in points.items():
            pixel = project_world_point_to_camera_pixel(point, intrinsics=intrinsics, camera_to_world=transform)
            landmarks.append({
                "key": landmark_id, "x_px": pixel["u"], "y_px": pixel["v"],
                "visibility": 0.99, "presence": 0.99,
            })
        frame = _pose_frame(source_id, 1, slot, "2026-12-29T10:00:00+00:00")
        frame["payload"]["landmarks"] = landmarks
        frames.append(frame)
    result = triangulate_synchronized_pose_skeleton(
        frames, states, landmark_ids=list(points), min_landmarks=4, now=now,
    )
    assert result["status"] == "estimated_unverified"
    assert result["capture_slot_ms"] == slot
    assert result["landmark_count"] == 5
    assert result["world_state_updated"] is False
    assert result["landmarks"]["nose"]["position_m"]["x"] == pytest.approx(0.25, abs=1e-4)



def test_latest_camera_pose_skeleton_endpoint_returns_partial_3d_pose_without_world_mutation():
    from app.ai.camera_geometry import project_world_point_to_camera_pixel

    entity_id = create_life()
    sim = make_simulation(entity_id)
    now = datetime.now(timezone.utc)
    frame_time = now - timedelta(seconds=0.25)
    slot_ms = int(frame_time.timestamp() * 1000) // 500 * 500
    intrinsics = {"fx": 900.0, "fy": 900.0, "cx": 640.0, "cy": 360.0}
    transforms = [
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
        [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    ]
    points = {
        "nose": {"x": 0.25, "y": -0.15, "z": 5.0},
        "left_shoulder": {"x": -0.2, "y": -0.4, "z": 5.1},
        "right_shoulder": {"x": 0.7, "y": -0.4, "z": 5.1},
        "left_hip": {"x": -0.1, "y": 0.5, "z": 5.0},
        "right_hip": {"x": 0.6, "y": 0.5, "z": 5.0},
    }
    with SessionLocal() as db:
        for index, transform in enumerate(transforms):
            source_id, sync_id = f"skeleton-camera-{index}", f"skeleton-sync-{index}"
            db.add(CameraSourceHeartbeatRecord(
                heartbeat_id=f"skeleton-heartbeat-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                source_id=source_id, last_heartbeat_at=now,
                last_sync_id=sync_id, clock_offset_ms=0.0,
                clock_round_trip_ms=1.0, clock_synced_at=now,
                created_at=now, updated_at=now,
            ))
            db.add(CameraCalibrationRecord(
                camera_id=f"skeleton-calibration-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                source_id=source_id, revision=1,
                image_width=1280, image_height=720, intrinsics=intrinsics,
                camera_to_world=transform, distortion_model="none",
                distortion_coefficients=[],
                calibration_status="geometry_validated_unverified",
                created_at=now - timedelta(minutes=1), updated_at=now - timedelta(minutes=1),
            ))
            landmarks = []
            for landmark_id, point in points.items():
                pixel = project_world_point_to_camera_pixel(point, intrinsics=intrinsics, camera_to_world=transform)
                landmarks.append({
                    "key": landmark_id, "x_px": pixel["u"], "y_px": pixel["v"],
                    "visibility": 0.99, "presence": 0.99,
                })
            db.add(WorldObservationRecord(
                observation_id=f"skeleton-observation-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                subject_object_id=None, observation_type="visual",
                external_observation_id=f"{source_id}:1", request_sha256=None,
                payload={
                    "schema": "my-digital-life.pose-landmarks-2d.v1",
                    "source_id": source_id, "frame_sequence": 1,
                    "clock_sync_id": sync_id, "capture_slot_ms": slot_ms,
                    "source_clock_observed_at": frame_time.isoformat(),
                    "frame_timestamp_basis": "video_frame_capture_time",
                    "image_width": 1280, "image_height": 720,
                    "landmarks": landmarks,
                },
                world_update_result=None, observed_at=frame_time, created_at=now,
            ))
        db.commit()
    response = client.get(
        f"/api/v1/life/{entity_id}/simulations/{sim['simulation_id']}/cameras/pose-skeleton/latest"
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "estimated_unverified"
    assert result["landmark_count"] == 5
    assert result["world_state_updated"] is False
    assert result["landmarks"]["nose"]["position_m"]["x"] == pytest.approx(0.25, abs=1e-4)
