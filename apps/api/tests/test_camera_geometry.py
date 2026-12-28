import pytest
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
