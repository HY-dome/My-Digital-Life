import io
import json
import math
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
import xml.etree.ElementTree as ET
from pathlib import Path

from tools.import_opensim_body_parameters import (
    build_profile,
    evaluate_transform_axis,
    evaluate_spatial_transform_axes,
    compose_opensim_spatial_transform,
    compose_opensim_joint_frame_transform,
    resolve_opensim_frame_socket,
    opensim_offset_frame_transform,
    resolve_opensim_frame_transform,
    audit_opensim_joint_body_graph,
    compute_opensim_body_world_transforms,
    build_opensim_joint_body_transforms,
    compose_opensim_native_joint_motion,
    compose_opensim_ellipsoid_joint_motion,
    compute_opensim_native_joint_velocity_jacobian,
    compute_opensim_custom_joint_velocity_jacobian,
    compute_opensim_custom_joint_acceleration_kinematics,
    compute_opensim_model_world_fk,
    main,
    parse_opensim_bodies,
    parse_opensim_structure,
    parse_function_definition,
    resolve_transform_axis_function,
    validate_coordinate_state,
    validate_spatial_transform_layout,
    validate_inertia,
)


def write_model(xml: str, directory: str) -> Path:
    path = Path(directory) / "subject.osim"
    path.write_text(xml, encoding="utf-8")
    return path


def finite_difference_spatial_jacobian(joint_type, coordinates, values, properties=None, epsilon=1e-6):
    """以 Xdot*X^-1 的空间速度定义，对位置变换做中心差分。"""
    base = compose_opensim_native_joint_motion(
        joint_type, coordinates, values, properties
    )["homogeneous_matrix_4x4"]
    columns = []
    for coordinate in coordinates:
        name = coordinate["name"]
        plus_values = dict(values)
        minus_values = dict(values)
        plus_values[name] += epsilon
        minus_values[name] -= epsilon
        plus = compose_opensim_native_joint_motion(
            joint_type, coordinates, plus_values, properties
        )["homogeneous_matrix_4x4"]
        minus = compose_opensim_native_joint_motion(
            joint_type, coordinates, minus_values, properties
        )["homogeneous_matrix_4x4"]
        rotation_dot = [
            [(plus[i][j] - minus[i][j]) / (2.0 * epsilon) for j in range(3)]
            for i in range(3)
        ]
        rotation = [row[:3] for row in base[:3]]
        spatial_skew = [
            [sum(rotation_dot[i][k] * rotation[j][k] for k in range(3))
             for j in range(3)]
            for i in range(3)
        ]
        angular = [
            0.5 * (spatial_skew[2][1] - spatial_skew[1][2]),
            0.5 * (spatial_skew[0][2] - spatial_skew[2][0]),
            0.5 * (spatial_skew[1][0] - spatial_skew[0][1]),
        ]
        linear = [
            (plus[i][3] - minus[i][3]) / (2.0 * epsilon)
            for i in range(3)
        ]
        columns.append([*angular, *linear])
    return [[columns[column][row] for column in range(len(columns))]
            for row in range(6)]


class OpenSimBodyParameterImportTests(unittest.TestCase):
    def test_imports_opensim_body_mass_com_and_inertia_components(self):
        xml = """<OpenSimDocument><Model><BodySet><objects>
        <Body name="ground"><mass>0</mass><mass_center>0 0 0</mass_center>
        <inertia_xx>0</inertia_xx><inertia_yy>0</inertia_yy><inertia_zz>0</inertia_zz>
        <inertia_xy>0</inertia_xy><inertia_xz>0</inertia_xz><inertia_yz>0</inertia_yz></Body>
        <Body name="pelvis"><mass>10</mass><mass_center>0.1 0.2 0.3</mass_center>
        <inertia_xx>1.5</inertia_xx><inertia_yy>2</inertia_yy><inertia_zz>2.5</inertia_zz>
        <inertia_xy>0</inertia_xy><inertia_xz>0</inertia_xz><inertia_yz>0</inertia_yz></Body>
        </objects></BodySet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            bodies = parse_opensim_bodies(write_model(xml, directory))
        self.assertEqual(len(bodies), 1)
        self.assertEqual(bodies[0]["segment_id"], "pelvis")
        self.assertEqual(bodies[0]["mass_kg"], 10)
        self.assertEqual(bodies[0]["center_of_mass_local_m"], {"x": 0.1, "y": 0.2, "z": 0.3})
        self.assertEqual(bodies[0]["inertia_tensor_com_local_kg_m2"]["xy"], 0)

    def test_imports_six_value_opensim_inertia_vector(self):
        xml = """<OpenSimDocument><Model><BodySet><objects>
        <Body name="trunk"><mass>20</mass><mass_center>0 0 0</mass_center>
        <inertia>1 2 2.5 0 0 0</inertia></Body>
        </objects></BodySet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            bodies = parse_opensim_bodies(write_model(xml, directory))
        self.assertEqual(bodies[0]["inertia_tensor_com_local_kg_m2"]["zz"], 2.5)

    def test_namespaced_xml_and_candidate_profile_provenance(self):
        xml = """<o:OpenSimDocument xmlns:o="urn:opensim"><o:Model><o:BodySet><o:objects>
        <o:Body name="torso"><o:mass>30</o:mass><o:mass_center>0 0 0</o:mass_center>
        <o:inertia>2 3 3.5 0 0 0</o:inertia></o:Body>
        </o:objects></o:BodySet></o:Model></o:OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            model = write_model(xml, directory)
            args = type("Args", (), {
                "model": str(model), "retrieved_at": "2026-12-27",
                "source_title": "AddBiomechanics 1.0 Core Dataset",
                "source_author": "AddBiomechanics contributors",
                "source_version": "1.0", "source_url": "https://addbiomechanics.org/download_data.html",
                "license": "CC BY 4.0", "sample_description": "单个受试者经缩放和动力学优化的 OpenSim 模型",
                "profile_id": "subject-1", "profile_label": "测试模型",
                "reference_population": "样本群体信息待原始数据核验",
                "reference_body_mass_kg": 70.0, "reference_stature_m": None,
                "coverage": "partial_body"
            })()
            profile = build_profile(args)
        self.assertEqual(profile["review_status"], "candidate")
        self.assertEqual(profile["segments"][0]["review_status"], "candidate")
        self.assertIsNone(profile["reviewer"])
        self.assertEqual(profile["segments"][0]["source"]["evidence_kind"], "open_dataset")
        self.assertIn("Body name=torso", profile["segments"][0]["source"]["locator"])

    def test_rejects_invalid_mass_center_and_inertia(self):
        invalid_center = """<OpenSimDocument><Model><BodySet><objects><Body name="arm">
        <mass>2</mass><mass_center>0 0</mass_center><inertia>1 1 1 0 0 0</inertia>
        </Body></objects></BodySet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "三个有限数值"):
                parse_opensim_bodies(write_model(invalid_center, directory))
        invalid_inertia = """<OpenSimDocument><Model><BodySet><objects><Body name="arm">
        <mass>2</mass><mass_center>0 0 0</mass_center><inertia>1 1 3 0 0 0</inertia>
        </Body></objects></BodySet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "三角不等式"):
                parse_opensim_bodies(write_model(invalid_inertia, directory))

    def test_rejects_ambiguous_duplicate_or_missing_body_data(self):
        duplicate = """<OpenSimDocument><Model><BodySet><objects>
        <Body name="arm"><mass>1</mass><mass_center>0 0 0</mass_center><inertia>1 1 1 0 0 0</inertia></Body>
        <Body name="arm"><mass>1</mass><mass_center>0 0 0</mass_center><inertia>1 1 1 0 0 0</inertia></Body>
        </objects></BodySet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "重复"):
                parse_opensim_bodies(write_model(duplicate, directory))
        missing = "<OpenSimDocument><Model><BodySet><objects/></BodySet></Model></OpenSimDocument>"
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "没有 Body"):
                parse_opensim_bodies(write_model(missing, directory))

    def test_rejects_non_ground_zero_mass_and_negative_mass(self):
        for mass in ("0", "-1"):
            xml = f"""<OpenSimDocument><Model><BodySet><objects><Body name="body">
            <mass>{mass}</mass><mass_center>0 0 0</mass_center><inertia>1 1 1 0 0 0</inertia>
            </Body></objects></BodySet></Model></OpenSimDocument>"""
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, "质量必须大于 0"):
                    parse_opensim_bodies(write_model(xml, directory))

    def test_rejects_invalid_source_url_and_retrieval_date(self):
        xml = """<OpenSimDocument><Model><BodySet><objects>
        <Body name="pelvis"><mass>10</mass><mass_center>0 0 0</mass_center>
        <inertia>1 2 2.5 0 0 0</inertia></Body>
        </objects></BodySet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            model = write_model(xml, directory)
            args = type("Args", (), {
                "model": str(model), "retrieved_at": "not-a-date",
                "source_title": "Dataset", "source_author": "Author",
                "source_version": "1", "source_url": "https://example.org/data",
                "license": "CC BY 4.0", "sample_description": "Test sample",
                "profile_id": "subject", "profile_label": "Test profile",
                "reference_population": "Unknown population",
                "reference_body_mass_kg": None, "reference_stature_m": None,
                "coverage": "partial_body"
            })()
            with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
                build_profile(args)
            args.retrieved_at = "2026-12-27"
            args.source_url = "file:///tmp/dataset"
            with self.assertRaisesRegex(ValueError, "HTTP"):
                build_profile(args)

    def test_exports_joint_sockets_frames_and_coordinates_as_unreviewed_candidates(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects>
          <Body name="pelvis"><mass>10</mass><mass_center>0 0 0</mass_center>
          <inertia>1 2 2.5 0 0 0</inertia></Body>
          <Body name="femur_r"><mass>5</mass><mass_center>0 0 0</mass_center>
          <inertia>0.5 0.8 1 0 0 0</inertia></Body>
        </objects></BodySet>
        <JointSet><objects>
          <CustomJoint name="hip_r">
            <socket_parent_frame>/jointset/hip_r/hip_offset</socket_parent_frame>
            <socket_child_frame>/bodyset/femur_r</socket_child_frame>
            <coordinates>
              <Coordinate name="hip_flexion_r">
                <motion_type>rotational</motion_type>
                <default_value>0.1</default_value><range>-1.5 1.5</range>
                <clamped>true</clamped><locked>false</locked>
              </Coordinate>
            </coordinates>
            <SpatialTransform><rotation1><TransformAxis name="rotation1">
              <coordinates>hip_flexion_r</coordinates><axis>0 0 1</axis>
              <function><LinearFunction><coefficients>1 0</coefficients></LinearFunction></function>
            </TransformAxis></rotation1></SpatialTransform>
            <frames><PhysicalOffsetFrame name="hip_offset">
              <socket_parent>/bodyset/pelvis</socket_parent>
              <translation>0.0 0.1 0.0</translation>
              <orientation>0 0 0</orientation>
            </PhysicalOffsetFrame></frames>
          </CustomJoint>
        </objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        self.assertEqual(structure["joint_count"], 1)
        joint = structure["joints"][0]
        self.assertEqual(joint["name"], "hip_r")
        self.assertEqual(joint["joint_type"], "CustomJoint")
        self.assertEqual(joint["parent_frame_socket"], "/jointset/hip_r/hip_offset")
        self.assertEqual(joint["child_frame_socket"], "/bodyset/femur_r")
        self.assertEqual(joint["coordinates"][0]["name"], "hip_flexion_r")
        self.assertEqual(joint["coordinates"][0]["range_raw"], "-1.5 1.5")
        self.assertEqual(joint["coordinates"][0]["motion_type_effective"], "rotational")
        self.assertFalse(joint["coordinates"][0]["motion_type_defaulted"])
        self.assertEqual(joint["coordinates"][0]["unit_status"], "radian")
        self.assertEqual(joint["coordinates"][0]["speed_unit"], "radian_per_second")
        self.assertEqual(joint["spatial_transform_axes"][0]["name"], "rotation1")
        self.assertEqual(joint["spatial_transform_axes"][0]["axis_kind"], "rotational")
        self.assertEqual(joint["spatial_transform_axes"][0]["output_unit"], "radian")
        self.assertEqual(joint["spatial_transform_axes"][0]["function_type"], "LinearFunction")
        self.assertEqual(joint["spatial_transform_axes"][0]["coordinates_raw"], "hip_flexion_r")
        self.assertEqual(joint["spatial_transform_axes"][0]["axis_raw"], "0 0 1")
        self.assertIn("LinearFunction", joint["spatial_transform_axes"][0]["function_xml"])
        self.assertEqual(joint["frames"][0]["translation_raw"], "0.0 0.1 0.0")
        self.assertEqual(joint["review_status"], "candidate")
        self.assertIsNone(joint["anatomical_mapping"])
        self.assertIn("pelvis", [body["name"] for body in structure["body_names"]])

        self.assertEqual(structure["structure_audit"]["status"], "passed")
        self.assertEqual(structure["structure_audit"]["error_count"], 0)
        self.assertEqual(structure["structure_audit"]["warning_count"], 0)
        joint_transforms = build_opensim_joint_body_transforms(
            structure, {"hip_flexion_r": 0.25}
        )
        hip_transform = joint_transforms["hip_r"]
        self.assertEqual(hip_transform["parent_body"], "pelvis")
        self.assertEqual(hip_transform["child_body"], "femur_r")
        self.assertAlmostEqual(
            hip_transform["body_transform_parent_to_child"][1][3], 0.1, places=7
        )
        self.assertEqual(
            hip_transform["execution"],
            "custom_joint_frame_and_spatial_transform_composition",
        )
        self.assertEqual(
            hip_transform["spatial_velocity_jacobian_status"],
            "available_custom_spatial_transform",
        )
        self.assertEqual(
            hip_transform["spatial_velocity_jacobian_6xn"][2],
            [1.0],
        )
        self.assertEqual(
            hip_transform["generalized_speed_convention"], "coordinate_rates"
        )
        world_fk = compute_opensim_model_world_fk(
            structure, {"hip_flexion_r": 0.25}
        )
        self.assertEqual(
            world_fk["pipeline"], "osim_xml_to_custom_joint_to_body_world_fk"
        )
        self.assertAlmostEqual(
            world_fk["body_world_transforms"]["femur_r"][1][3], 0.1, places=7
        )
        self.assertEqual(world_fk["unsupported_joint_types"], [])
        with self.assertRaisesRegex(ValueError, "超出 clamped range"):
            compute_opensim_model_world_fk(
                structure, {"hip_flexion_r": 2.0}
            )
        with self.assertRaisesRegex(ValueError, "未声明的 Coordinate"):
            compute_opensim_model_world_fk(
                structure, {"hip_flexion_typo": 0.25}
            )

    def test_resolves_joint_owned_frame_socket_recursively_to_body(self):
        bodies = {"pelvis", "femur"}
        joints = [
            {"name": "hip", "frames": [
                {"name": "child_frame", "socket_parent": "/bodyset/femur"}
            ]},
            {"name": "knee", "frames": [
                {"name": "parent_frame", "socket_parent": "/jointset/hip/child_frame"}
            ]},
        ]
        result = resolve_opensim_frame_socket(
            "/jointset/knee/parent_frame", bodies, joints
        )
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["body"], "femur")
        self.assertEqual(len(result["chain"]), 3)

    def test_native_weld_pin_slider_joint_mobilizers(self):
        weld = compose_opensim_native_joint_motion("WeldJoint", [], {})
        self.assertEqual(weld["homogeneous_matrix_4x4"][0][0], 1.0)
        pin = compose_opensim_native_joint_motion(
            "PinJoint",
            [{"name": "knee_flexion", "motion_type_effective": "rotational"}],
            {"knee_flexion": math.pi / 2},
        )
        self.assertAlmostEqual(pin["homogeneous_matrix_4x4"][0][0], 0.0, places=7)
        self.assertAlmostEqual(pin["homogeneous_matrix_4x4"][1][0], 1.0, places=7)
        slider = compose_opensim_native_joint_motion(
            "SliderJoint",
            [{"name": "prismatic", "motion_type_effective": "translational"}],
            {"prismatic": 0.25},
        )
        self.assertEqual(slider["homogeneous_matrix_4x4"][0][3], 0.25)
        self.assertEqual(len(slider["homogeneous_matrix_4x4"]), 4)
        self.assertTrue(all(len(row) == 4 for row in slider["homogeneous_matrix_4x4"]))
        with self.assertRaisesRegex(ValueError, "必须为 rotational"):
            compose_opensim_native_joint_motion(
                "PinJoint",
                [{"name": "bad", "motion_type_effective": "translational"}],
                {"bad": 0.1},
            )
        with self.assertRaisesRegex(ValueError, "尚未实现"):
            compose_opensim_native_joint_motion("ScotchYokeJoint", [], {})

    def test_native_joint_spatial_velocity_jacobians_match_finite_differences(self):
        cases = [
            ("PinJoint", ["rotational"], [0.37], None),
            ("SliderJoint", ["translational"], [0.23], None),
            ("PlanarJoint", ["rotational", "translational", "translational"],
             [0.37, 0.23, -0.14], None),
            ("UniversalJoint", ["rotational", "rotational"],
             [0.31, -0.47], None),
            ("GimbalJoint", ["rotational"] * 3,
             [0.31, -0.47, 0.22], None),
            ("BallJoint", ["rotational"] * 3,
             [0.31, -0.47, 0.22], None),
            ("FreeJoint", ["rotational"] * 3 + ["translational"] * 3,
             [0.31, -0.47, 0.22, 0.11, -0.08, 0.16], None),
            ("EllipsoidJoint", ["rotational"] * 3,
             [0.31, -0.47, 0.22],
             {"radii_x_y_z": [0.21, 0.34, 0.42], "mirror_axis": None}),
            ("EllipsoidJoint", ["rotational"] * 3,
             [0.31, -0.47, 0.22],
             {"radii_x_y_z": [0.21, 0.34, 0.42], "mirror_axis": "x"}),
            ("EllipsoidJoint", ["rotational"] * 3,
             [0.31, -0.47, 0.22],
             {"radii_x_y_z": [0.21, 0.34, 0.42], "mirror_axis": "y"}),
            ("EllipsoidJoint", ["rotational"] * 3,
             [0.31, -0.47, 0.22],
             {"radii_x_y_z": [0.21, 0.34, 0.42], "mirror_axis": "z"}),
        ]
        for joint_type, motion_types, values_list, properties in cases:
            with self.subTest(joint_type=joint_type, properties=properties):
                names = [f"q{index}" for index in range(len(motion_types))]
                coordinates = [
                    {"name": name, "motion_type_effective": motion}
                    for name, motion in zip(names, motion_types)
                ]
                values = dict(zip(names, values_list))
                jacobian_result = compute_opensim_native_joint_velocity_jacobian(
                    joint_type, coordinates, values, properties
                )
                analytic = jacobian_result["spatial_velocity_jacobian_6xn"]
                self.assertEqual(
                    jacobian_result["jacobian_semantics"],
                    "coordinate_rate_qdot_to_parent_frame_spatial_velocity",
                )
                self.assertEqual(
                    jacobian_result["input_rate_convention"],
                    "OpenSim Coordinate rates qdot",
                )
                numeric = finite_difference_spatial_jacobian(
                    joint_type, coordinates, values, properties
                )
                for row in range(6):
                    for column in range(len(coordinates)):
                        self.assertAlmostEqual(
                            analytic[row][column], numeric[row][column],
                            delta=2e-6,
                            msg=f"{joint_type} J[{row},{column}] analytic="
                                f"{analytic[row][column]} numeric={numeric[row][column]}",
                        )

    def test_native_ellipsoid_joint_matches_simbody_surface_kinematics(self):
        coordinates = [
            {"name": "rx", "motion_type_effective": "rotational"},
            {"name": "ry", "motion_type_effective": "rotational"},
            {"name": "rz", "motion_type_effective": "rotational"},
        ]
        radii = [2.0, 3.0, 4.0]
        neutral = compose_opensim_ellipsoid_joint_motion(
            coordinates, {"rx": 0.0, "ry": 0.0, "rz": 0.0}, radii
        )
        self.assertEqual([neutral["homogeneous_matrix_4x4"][i][3] for i in range(3)],
                         [0.0, 0.0, 4.0])
        latitude = compose_opensim_ellipsoid_joint_motion(
            coordinates, {"rx": math.pi / 2, "ry": 0.0, "rz": 0.0}, radii
        )
        self.assertAlmostEqual(latitude["homogeneous_matrix_4x4"][1][3], -3.0, places=7)
        longitude = compose_opensim_ellipsoid_joint_motion(
            coordinates, {"rx": 0.0, "ry": math.pi / 2, "rz": 0.0}, radii
        )
        self.assertAlmostEqual(longitude["homogeneous_matrix_4x4"][0][3], 2.0, places=7)
        spin = compose_opensim_ellipsoid_joint_motion(
            coordinates, {"rx": 0.0, "ry": 0.0, "rz": math.pi / 2}, radii
        )
        self.assertEqual([spin["homogeneous_matrix_4x4"][i][3] for i in range(3)],
                         [0.0, 0.0, 4.0])
        mirrored = compose_opensim_ellipsoid_joint_motion(
            coordinates, {"rx": 0.0, "ry": 0.0, "rz": 0.0}, radii, "y"
        )
        self.assertEqual([mirrored["homogeneous_matrix_4x4"][i][3] for i in range(3)],
                         [0.0, 0.0, 4.0])
        self.assertEqual(mirrored["homogeneous_matrix_4x4"][1][1], 1.0)
        with self.assertRaisesRegex(ValueError, "正的有限半轴长度"):
            compose_opensim_ellipsoid_joint_motion(coordinates, {"rx": 0, "ry": 0, "rz": 0}, [2, 0, 4])
        with self.assertRaisesRegex(ValueError, "mirror_axis"):
            compose_opensim_ellipsoid_joint_motion(coordinates, {"rx": 0, "ry": 0, "rz": 0}, radii, "q")

    def test_native_ellipsoid_joint_runs_through_body_world_fk(self):
        structure = {
            "body_names": [{"name": "pelvis"}, {"name": "scapula"}],
            "body_frames": {},
            "body_joint_graph": {
                "status": "passed",
                "edges": [{"parent": "pelvis", "child": "scapula", "joint": "shoulder"}],
            },
            "joints": [{
                "name": "shoulder",
                "joint_type": "EllipsoidJoint",
                "parent_frame_socket": "/bodyset/pelvis",
                "child_frame_socket": "/bodyset/scapula",
                "frames": [],
                "ellipsoid_properties": {"radii_x_y_z": [0.1, 0.2, 0.3], "mirror_axis": "y"},
                "coordinates": [
                    {"name": "rx", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                    {"name": "ry", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                    {"name": "rz", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                ],
            }],
        }
        result = compute_opensim_model_world_fk(
            structure, {"rx": 0.0, "ry": 0.0, "rz": 0.0}
        )
        matrix = result["body_world_transforms"]["scapula"]
        self.assertEqual([matrix[i][3] for i in range(3)], [0.0, 0.0, 0.3])
        joint_result = result["joint_body_transforms"]["shoulder"]
        self.assertEqual(
            joint_result["spatial_velocity_jacobian_status"],
            "available_native_mobilizer",
        )
        self.assertEqual(
            joint_result["generalized_speed_convention"],
            "angular_velocity_in_parent_frame_with_ellipsoid_surface_coupling",
        )
        self.assertEqual(len(joint_result["spatial_velocity_jacobian_6xn"]), 6)
        self.assertIn("EllipsoidJoint", result["supported_joint_types"])

    def test_parser_preserves_ellipsoid_joint_radii_and_mirror_axis(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"/><Body name="scapula"/></objects></BodySet>
        <JointSet><objects><EllipsoidJoint name="shoulder">
          <socket_parent_frame>/bodyset/pelvis</socket_parent_frame>
          <socket_child_frame>/bodyset/scapula</socket_child_frame>
          <radii_x_y_z>0.1 0.2 0.3</radii_x_y_z><mirror_axis>y</mirror_axis>
          <CoordinateSet><objects>
            <Coordinate name="rx"><motion_type>rotational</motion_type></Coordinate>
            <Coordinate name="ry"><motion_type>rotational</motion_type></Coordinate>
            <Coordinate name="rz"><motion_type>rotational</motion_type></Coordinate>
          </objects></CoordinateSet>
        </EllipsoidJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        joint = structure["joints"][0]
        self.assertEqual(joint["ellipsoid_properties"]["radii_x_y_z"], [0.1, 0.2, 0.3])
        self.assertEqual(joint["ellipsoid_properties"]["mirror_axis"], "y")

    def test_native_universal_gimbal_and_planar_joint_transforms(self):
        universal = compose_opensim_native_joint_motion(
            "UniversalJoint",
            [
                {"name": "ux", "motion_type_effective": "rotational"},
                {"name": "uy", "motion_type_effective": "rotational"},
            ],
            {"ux": math.pi / 2, "uy": 0.0},
        )
        self.assertEqual(universal["rotation_sequence"], "body_fixed_XY")
        self.assertAlmostEqual(universal["homogeneous_matrix_4x4"][2][1], 1.0, places=7)

        gimbal = compose_opensim_native_joint_motion(
            "GimbalJoint",
            [
                {"name": "gx", "motion_type_effective": "rotational"},
                {"name": "gy", "motion_type_effective": "rotational"},
                {"name": "gz", "motion_type_effective": "rotational"},
            ],
            {"gx": 0.0, "gy": 0.0, "gz": math.pi / 2},
        )
        self.assertAlmostEqual(gimbal["homogeneous_matrix_4x4"][1][0], 1.0, places=7)

        planar = compose_opensim_native_joint_motion(
            "PlanarJoint",
            [
                {"name": "rz", "motion_type_effective": "rotational"},
                {"name": "tx", "motion_type_effective": "translational"},
                {"name": "ty", "motion_type_effective": "translational"},
            ],
            {"rz": math.pi / 2, "tx": 0.4, "ty": -0.2},
        )
        matrix = planar["homogeneous_matrix_4x4"]
        self.assertAlmostEqual(matrix[1][0], 1.0, places=7)
        self.assertEqual([matrix[0][3], matrix[1][3], matrix[2][3]], [0.4, -0.2, 0.0])
        self.assertEqual(planar["translation_axes"], "parent_frame_xy")

    def test_native_planar_joint_runs_through_body_world_fk(self):
        structure = {
            "body_names": [{"name": "ground_body"}, {"name": "platform"}],
            "body_frames": {},
            "body_joint_graph": {
                "status": "passed",
                "edges": [{"parent": "ground_body", "child": "platform", "joint": "planar"}],
            },
            "joints": [{
                "name": "planar",
                "joint_type": "PlanarJoint",
                "parent_frame_socket": "/bodyset/ground_body",
                "child_frame_socket": "/bodyset/platform",
                "frames": [],
                "coordinates": [
                    {"name": "rz", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                    {"name": "tx", "motion_type_effective": "translational", "locked": False, "clamped": False},
                    {"name": "ty", "motion_type_effective": "translational", "locked": False, "clamped": False},
                ],
            }],
        }
        result = compute_opensim_model_world_fk(
            structure, {"rz": 0.0, "tx": 0.3, "ty": 0.6}
        )
        self.assertEqual(
            [result["body_world_transforms"]["platform"][i][3] for i in range(3)],
            [0.3, 0.6, 0.0],
        )
        joint_result = result["joint_body_transforms"]["planar"]
        self.assertEqual(
            joint_result["spatial_velocity_jacobian_6xn"],
            [[0, 0, 0], [0, 0, 0], [1, 0, 0],
             [0, 1, 0], [0, 0, 1], [0, 0, 0]],
        )
        self.assertEqual(joint_result["spatial_velocity_jacobian_status"], "available_native_mobilizer")
        self.assertIn("PlanarJoint", result["supported_joint_types"])

    def test_native_mobilizer_mixed_angle_reference_matrices(self):
        x, y, z = 0.31, -0.47, 0.82
        expected_xyz = [
            [0.6082467939519683, -0.6518664358307620, -0.4528862853790683],
            [0.6020411696548933, 0.7507149790972706, -0.2719806062930821],
            [0.5172835467011488, -0.1072248571753943, 0.8490704106939522],
        ]
        expected_xy = [
            [0.8915682881953290, 0.0, -0.4528862853790683],
            [-0.1381568726816748, 0.9523335698857134, -0.2719806062930821],
            [0.4312988129073281, 0.3050586364434435, 0.8490704106939522],
        ]
        def assert_rotation(actual, expected):
            matrix = actual["homogeneous_matrix_4x4"]
            for row in range(3):
                for column in range(3):
                    self.assertAlmostEqual(matrix[row][column], expected[row][column], places=10)

        universal = compose_opensim_native_joint_motion(
            "UniversalJoint",
            [
                {"name": "ux", "motion_type_effective": "rotational"},
                {"name": "uy", "motion_type_effective": "rotational"},
            ],
            {"ux": x, "uy": y},
        )
        assert_rotation(universal, expected_xy)
        gimbal = compose_opensim_native_joint_motion(
            "GimbalJoint",
            [{"name": n, "motion_type_effective": "rotational"} for n in ("gx", "gy", "gz")],
            {"gx": x, "gy": y, "gz": z},
        )
        assert_rotation(gimbal, expected_xyz)
        free = compose_opensim_native_joint_motion(
            "FreeJoint",
            [
                {"name": n, "motion_type_effective": kind}
                for n, kind in (
                    ("rx", "rotational"), ("ry", "rotational"), ("rz", "rotational"),
                    ("tx", "translational"), ("ty", "translational"), ("tz", "translational"),
                )
            ],
            {"rx": x, "ry": y, "rz": z, "tx": 0.4, "ty": -0.2, "tz": 0.7},
        )
        assert_rotation(free, expected_xyz)
        self.assertEqual(
            [free["homogeneous_matrix_4x4"][i][3] for i in range(3)],
            [0.4, -0.2, 0.7],
        )

    def test_ellipsoid_joint_mixed_pose_remains_on_configured_surface(self):
        coordinates = [
            {"name": name, "motion_type_effective": "rotational"}
            for name in ("rx", "ry", "rz")
        ]
        radii = [2.0, 3.0, 4.0]
        result = compose_opensim_ellipsoid_joint_motion(
            coordinates, {"rx": 0.31, "ry": -0.47, "rz": 0.82}, radii
        )
        matrix = result["homogeneous_matrix_4x4"]
        expected_translation = [-0.9057725707581366, -0.8159418188792464, 3.3962816427758087]
        for axis in range(3):
            self.assertAlmostEqual(matrix[axis][3], expected_translation[axis], places=10)
        surface_value = sum(
            (matrix[axis][3] / radii[axis]) ** 2 for axis in range(3)
        )
        self.assertAlmostEqual(surface_value, 1.0, places=12)
        rotation = [[matrix[row][column] for column in range(3)] for row in range(3)]
        for row in range(3):
            for column in range(3):
                dot = sum(rotation[k][row] * rotation[k][column] for k in range(3))
                self.assertAlmostEqual(dot, 1.0 if row == column else 0.0, places=12)

    def test_native_joint_velocity_jacobian_matches_simbody_mobilizer_axes(self):
        universal = compute_opensim_native_joint_velocity_jacobian(
            "UniversalJoint",
            [
                {"name": "ux", "motion_type_effective": "rotational"},
                {"name": "uy", "motion_type_effective": "rotational"},
            ],
            {"ux": 0.31, "uy": -0.47},
        )["spatial_velocity_jacobian_6xn"]
        self.assertEqual([universal[row][0] for row in range(3)], [1.0, 0.0, 0.0])
        self.assertAlmostEqual(universal[0][1], 0.0, places=12)
        self.assertAlmostEqual(universal[1][1], math.cos(0.31), places=12)
        self.assertAlmostEqual(universal[2][1], math.sin(0.31), places=12)

        gimbal = compute_opensim_native_joint_velocity_jacobian(
            "GimbalJoint",
            [{"name": n, "motion_type_effective": "rotational"} for n in ("x", "y", "z")],
            {"x": 0.31, "y": -0.47, "z": 0.82},
        )["spatial_velocity_jacobian_6xn"]
        self.assertEqual([gimbal[row][0] for row in range(3)], [1.0, 0.0, 0.0])
        self.assertAlmostEqual(gimbal[1][1], math.cos(0.31), places=12)
        self.assertAlmostEqual(gimbal[2][1], math.sin(0.31), places=12)
        self.assertAlmostEqual(gimbal[0][2], math.sin(-0.47), places=12)
        self.assertAlmostEqual(gimbal[1][2], -math.sin(0.31) * math.cos(-0.47), places=12)
        self.assertAlmostEqual(gimbal[2][2], math.cos(0.31) * math.cos(-0.47), places=12)

        free = compute_opensim_native_joint_velocity_jacobian(
            "FreeJoint",
            [
                {"name": n, "motion_type_effective": kind}
                for n, kind in (
                    ("rx", "rotational"), ("ry", "rotational"), ("rz", "rotational"),
                    ("tx", "translational"), ("ty", "translational"), ("tz", "translational"),
                )
            ],
            {"rx": 0.1, "ry": 0.2, "rz": 0.3, "tx": 0.4, "ty": 0.5, "tz": 0.6},
        )["spatial_velocity_jacobian_6xn"]
        self.assertEqual(free, [
            [1, 0, math.sin(0.2), 0, 0, 0],
            [0, math.cos(0.1), -math.sin(0.1) * math.cos(0.2), 0, 0, 0],
            [0, math.sin(0.1), math.cos(0.1) * math.cos(0.2), 0, 0, 0],
            [0, 0, 0, 1, 0, 0],
            [0, 0, 0, 0, 1, 0],
            [0, 0, 0, 0, 0, 1],
        ])

        planar = compute_opensim_native_joint_velocity_jacobian(
            "PlanarJoint",
            [
                {"name": "rz", "motion_type_effective": "rotational"},
                {"name": "tx", "motion_type_effective": "translational"},
                {"name": "ty", "motion_type_effective": "translational"},
            ],
            {"rz": 0.2, "tx": 0.3, "ty": 0.4},
        )["spatial_velocity_jacobian_6xn"]
        self.assertEqual(planar, [
            [0, 0, 0], [0, 0, 0], [1, 0, 0],
            [0, 1, 0], [0, 0, 1], [0, 0, 0],
        ])

    def test_ellipsoid_velocity_jacobian_matches_surface_derivative_with_mirroring(self):
        coordinates = [
            {"name": name, "motion_type_effective": "rotational"}
            for name in ("rx", "ry", "rz")
        ]
        radii = [0.2, 0.3, 0.4]
        values = {"rx": 0.31, "ry": -0.47, "rz": 0.82}
        for mirror_axis in (None, "x", "y", "z"):
            result = compute_opensim_native_joint_velocity_jacobian(
                "EllipsoidJoint", coordinates, values,
                {"radii_x_y_z": radii, "mirror_axis": mirror_axis},
            )
            jacobian = result["spatial_velocity_jacobian_6xn"]
            pose = compose_opensim_ellipsoid_joint_motion(
                coordinates, values, radii, mirror_axis
            )["homogeneous_matrix_4x4"]
            signs = [-1.0 if mirror_axis == axis else 1.0 for axis in ("x", "y", "z")]
            determinant_sign = -1.0 if mirror_axis else 1.0
            q0, q1 = values["rx"], values["ry"]
            angular_axes = [
                [1.0, 0.0, 0.0],
                [0.0, math.cos(q0), math.sin(q0)],
                [math.sin(q1), -math.sin(q0) * math.cos(q1),
                 math.cos(q0) * math.cos(q1)],
            ]
            dn_dq = [
                [0.0, -math.cos(q0) * math.cos(q1),
                 -math.sin(q0) * math.cos(q1)],
                [math.cos(q1), math.sin(q0) * math.sin(q1),
                 -math.cos(q0) * math.sin(q1)],
                [0.0, 0.0, 0.0],
            ]
            for column, omega_unmirrored in enumerate(angular_axes):
                omega = [
                    determinant_sign * signs[i] * omega_unmirrored[i]
                    for i in range(3)
                ] if mirror_axis else omega_unmirrored
                expected_linear = [
                    signs[i] * radii[i] * dn_dq[column][i]
                    for i in range(3)
                ]
                for axis in range(3):
                    self.assertAlmostEqual(jacobian[axis][column], omega[axis], places=12)
                    self.assertAlmostEqual(jacobian[axis + 3][column], expected_linear[axis], places=12)
            self.assertEqual(result["jacobian_time_derivative"], "not_implemented")

    def test_native_ball_joint_composes_body_fixed_xyz_rotations(self):
        ball = compose_opensim_native_joint_motion(
            "BallJoint",
            [
                {"name": "rx", "motion_type_effective": "rotational"},
                {"name": "ry", "motion_type_effective": "rotational"},
                {"name": "rz", "motion_type_effective": "rotational"},
            ],
            {"rx": math.pi / 2, "ry": 0.0, "rz": 0.0},
        )
        matrix = ball["homogeneous_matrix_4x4"]
        self.assertAlmostEqual(matrix[1][1], 0.0, places=7)
        self.assertAlmostEqual(matrix[2][1], 1.0, places=7)
        self.assertEqual(ball["rotation_sequence"], "body_fixed_XYZ")
        with self.assertRaisesRegex(ValueError, "必须为 rotational"):
            compose_opensim_native_joint_motion(
                "BallJoint",
                [
                    {"name": "rx", "motion_type_effective": "translational"},
                    {"name": "ry", "motion_type_effective": "rotational"},
                    {"name": "rz", "motion_type_effective": "rotational"},
                ],
                {"rx": 0.0, "ry": 0.0, "rz": 0.0},
            )

    def test_native_free_joint_composes_xyz_rotation_then_parent_translation(self):
        free = compose_opensim_native_joint_motion(
            "FreeJoint",
            [
                {"name": "rx", "motion_type_effective": "rotational"},
                {"name": "ry", "motion_type_effective": "rotational"},
                {"name": "rz", "motion_type_effective": "rotational"},
                {"name": "tx", "motion_type_effective": "translational"},
                {"name": "ty", "motion_type_effective": "translational"},
                {"name": "tz", "motion_type_effective": "translational"},
            ],
            {
                "rx": 0.0, "ry": 0.0, "rz": math.pi / 2,
                "tx": 1.0, "ty": 2.0, "tz": 3.0,
            },
        )
        matrix = free["homogeneous_matrix_4x4"]
        self.assertAlmostEqual(matrix[0][0], 0.0, places=7)
        self.assertAlmostEqual(matrix[1][0], 1.0, places=7)
        self.assertEqual([matrix[i][3] for i in range(3)], [1.0, 2.0, 3.0])
        self.assertTrue(all(len(row) == 4 for row in matrix))
        with self.assertRaisesRegex(ValueError, "需要 6 个 Coordinate"):
            compose_opensim_native_joint_motion("FreeJoint", [], {})

    def test_native_ball_joint_runs_through_body_world_fk(self):
        structure = {
            "body_names": [{"name": "pelvis"}, {"name": "trunk"}],
            "body_frames": {},
            "body_joint_graph": {
                "status": "passed",
                "edges": [{"parent": "pelvis", "child": "trunk", "joint": "spine"}],
            },
            "joints": [{
                "name": "spine",
                "joint_type": "BallJoint",
                "parent_frame_socket": "/bodyset/pelvis",
                "child_frame_socket": "/bodyset/trunk",
                "frames": [],
                "coordinates": [
                    {"name": "rx", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                    {"name": "ry", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                    {"name": "rz", "motion_type_effective": "rotational", "locked": False, "clamped": False},
                ],
            }],
        }
        result = compute_opensim_model_world_fk(
            structure, {"rx": 0.0, "ry": 0.0, "rz": math.pi / 2}
        )
        matrix = result["body_world_transforms"]["trunk"]
        self.assertAlmostEqual(matrix[1][0], 1.0, places=7)
        self.assertIn("BallJoint", result["supported_joint_types"])
        self.assertIn("FreeJoint", result["supported_joint_types"])

    def test_native_pin_joint_runs_through_body_world_fk(self):
        structure = {
            "body_names": [{"name": "pelvis"}, {"name": "femur"}],
            "body_frames": {},
            "body_joint_graph": {
                "status": "passed",
                "edges": [{"parent": "pelvis", "child": "femur", "joint": "hip"}],
            },
            "joints": [{
                "name": "hip",
                "joint_type": "PinJoint",
                "parent_frame_socket": "/bodyset/pelvis",
                "child_frame_socket": "/bodyset/femur",
                "frames": [],
                "coordinates": [{
                    "name": "hip_rotation",
                    "motion_type_effective": "rotational",
                    "locked": False,
                    "clamped": False,
                }],
            }],
        }
        result = compute_opensim_model_world_fk(structure, {"hip_rotation": math.pi / 2})
        transform = result["body_world_transforms"]["femur"]
        self.assertAlmostEqual(transform[0][0], 0.0, places=7)
        self.assertAlmostEqual(transform[1][0], 1.0, places=7)
        self.assertEqual(result["supported_joint_types"],
                         ["CustomJoint", "WeldJoint", "PinJoint", "SliderJoint", "BallJoint", "FreeJoint", "EllipsoidJoint", "UniversalJoint", "GimbalJoint", "PlanarJoint"])

    def test_physical_offset_frame_builds_intrinsic_xyz_transform(self):
        result = opensim_offset_frame_transform("1 2 3", "0 0 1.5707963267948966")
        matrix = result["homogeneous_matrix_4x4"]
        self.assertAlmostEqual(matrix[0][0], 0.0, places=7)
        self.assertAlmostEqual(matrix[1][0], 1.0, places=7)
        self.assertEqual([matrix[i][3] for i in range(3)], [1.0, 2.0, 3.0])
        self.assertEqual(result["rotation_sequence"], "intrinsic_frame_fixed_XYZ")

    def test_physical_offset_frame_rejects_invalid_vectors(self):
        with self.assertRaisesRegex(ValueError, "三个有限数值"):
            opensim_offset_frame_transform("0 1", "0 0 0")
        with self.assertRaisesRegex(ValueError, "非数值"):
            opensim_offset_frame_transform("0 0 0", "x 0 0")

    def test_resolves_and_accumulates_nested_physical_offset_frames(self):
        body_frames = {
            "femur": [
                {"name": "offset_a", "type": "PhysicalOffsetFrame",
                 "socket_parent": "/bodyset/femur",
                 "offset_transform": opensim_offset_frame_transform("1 0 0", "0 0 0")},
                {"name": "offset_b", "type": "PhysicalOffsetFrame",
                 "socket_parent": "/bodyset/femur/offset_a",
                 "offset_transform": opensim_offset_frame_transform("0 2 0", "0 0 0")},
            ]
        }
        result = resolve_opensim_frame_transform(
            "/bodyset/femur/offset_b", {"femur"}, [], body_frames
        )
        self.assertEqual(result["body"], "femur")
        self.assertEqual([result["body_to_frame"][i][3] for i in range(3)],
                         [1.0, 2.0, 0.0])
        self.assertEqual(len(result["chain"]), 3)

    def test_frame_transform_resolution_rejects_unsupported_frame_and_cycles(self):
        unsupported = {"femur": [{"name": "custom", "type": "CustomFrame",
                                   "socket_parent": "/bodyset/femur"}]}
        with self.assertRaisesRegex(ValueError, "暂不支持非 PhysicalOffsetFrame"):
            resolve_opensim_frame_transform(
                "/bodyset/femur/custom", {"femur"}, [], unsupported
            )
        cyclic = {"femur": [{"name": "a", "type": "PhysicalOffsetFrame",
                             "socket_parent": "/bodyset/femur/b"},
                            {"name": "b", "type": "PhysicalOffsetFrame",
                             "socket_parent": "/bodyset/femur/a"}]}
        with self.assertRaisesRegex(ValueError, "循环引用"):
            resolve_opensim_frame_transform(
                "/bodyset/femur/a", {"femur"}, [], cyclic
            )

    def test_resolves_body_owned_offset_frame_socket(self):
        body_frames = {
            "femur": [
                {"name": "femur_offset", "socket_parent": "/bodyset/femur"}
            ]
        }
        result = resolve_opensim_frame_socket(
            "/bodyset/femur/femur_offset", {"femur"}, [], body_frames
        )
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["body"], "femur")
        self.assertEqual(len(result["chain"]), 2)

    def test_frame_socket_resolution_reports_missing_and_unclassified_paths(self):
        self.assertEqual(
            resolve_opensim_frame_socket("/bodyset/ghost", {"pelvis"}, [])["reason"],
            "body_not_found",
        )
        self.assertEqual(
            resolve_opensim_frame_socket("/components/custom/path", {"pelvis"}, [])["status"],
            "unclassified",
        )

    def test_frame_socket_resolution_stops_recursive_frame_cycles(self):
        joints = [
            {"name": "loop", "frames": [
                {"name": "a", "socket_parent": "/jointset/loop/b"},
                {"name": "b", "socket_parent": "/jointset/loop/a"},
            ]}
        ]
        result = resolve_opensim_frame_socket(
            "/jointset/loop/a", set(), joints
        )
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["reason"], "frame_socket_cycle")

    def test_joint_body_graph_detects_multiple_parents_and_cycles(self):
        bodies = {"a", "b", "c"}
        joints = [
            {"name": "ab", "parent_frame_socket": "/bodyset/a",
             "child_frame_socket": "/bodyset/b", "frames": []},
            {"name": "cb", "parent_frame_socket": "/bodyset/c",
             "child_frame_socket": "/bodyset/b", "frames": []},
            {"name": "ba", "parent_frame_socket": "/bodyset/b",
             "child_frame_socket": "/bodyset/a", "frames": []},
        ]
        result = audit_opensim_joint_body_graph(bodies, joints)
        codes = {issue["code"] for issue in result["issues"]}
        self.assertIn("body_multiple_joint_parents", codes)
        self.assertIn("body_joint_graph_cycle", codes)

    def test_computes_body_world_transforms_along_joint_chain(self):
        identity = [[1.0, 0.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0, 0.0],
                    [0.0, 0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0]]
        x_ab = [row[:] for row in identity]
        x_ab[0][3] = 1.0
        x_bc = [row[:] for row in identity]
        x_bc[1][3] = 2.0
        graph = {"status": "passed", "edges": [
            {"joint": "joint_ab", "parent": "a", "child": "b"},
            {"joint": "joint_bc", "parent": "b", "child": "c"},
        ]}
        result = compute_opensim_body_world_transforms(
            {"a", "b", "c"}, graph,
            {"joint_ab": {"body_transform_parent_to_child": x_ab},
             "joint_bc": {"body_transform_parent_to_child": x_bc}},
        )
        world = result["body_world_transforms"]
        self.assertEqual([world["b"][i][3] for i in range(3)], [1.0, 0.0, 0.0])
        self.assertEqual([world["c"][i][3] for i in range(3)], [1.0, 2.0, 0.0])
        self.assertEqual(result["execution"],
                         "world_forward_kinematics_from_explicit_joint_transforms")

    def test_world_fk_rejects_missing_joint_transform_and_invalid_graph(self):
        graph = {"status": "passed", "edges": [
            {"joint": "joint_ab", "parent": "a", "child": "b"}
        ]}
        with self.assertRaisesRegex(ValueError, "缺少已验证"):
            compute_opensim_body_world_transforms({"a", "b"}, graph, {})
        with self.assertRaisesRegex(ValueError, "未完全通过"):
            compute_opensim_body_world_transforms(
                {"a", "b"}, {"status": "errors", "edges": []}, {}
            )
        with self.assertRaisesRegex(ValueError, "未完全通过"):
            compute_opensim_body_world_transforms(
                {"a", "b"}, {"status": "warnings", "edges": []}, {}
            )

    def test_composes_parent_joint_and_child_frame_offsets(self):
        identity = [[1.0, 0.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0, 0.0],
                    [0.0, 0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0]]
        x_pf = [row[:] for row in identity]
        x_pf[0][3] = 1.0
        x_bm = [row[:] for row in identity]
        x_bm[2][3] = 3.0
        x_fm = [row[:] for row in identity]
        x_fm[1][3] = 2.0
        result = compose_opensim_joint_frame_transform(
            x_pf, {"homogeneous_matrix_4x4": x_fm}, x_bm
        )
        self.assertEqual(
            [row[3] for row in result["body_transform_parent_to_child"][:3]],
            [1.0, 2.0, -3.0],
        )
        self.assertEqual(
            result["composition"], "X_PB = X_PF * X_FM * inverse(X_BM)"
        )

    def test_joint_frame_composition_rejects_reverse_and_nonrigid_frames(self):
        identity = [[1.0, 0.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0, 0.0],
                    [0.0, 0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0]]
        with self.assertRaisesRegex(ValueError, "reverse=true"):
            compose_opensim_joint_frame_transform(
                identity, {"homogeneous_matrix_4x4": identity}, identity, reverse=True
            )
        invalid = [row[:] for row in identity]
        invalid[0][0] = 2.0
        with self.assertRaisesRegex(ValueError, "正交矩阵"):
            compose_opensim_joint_frame_transform(
                invalid, {"homogeneous_matrix_4x4": identity}, identity
            )

    def test_composes_opensim_spatial_transform_rotation_and_translation(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
                   [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        values = [0.0, 0.0, math.pi / 2.0, 0.25, -0.5, 1.25]
        evaluated = {"axes": [
            {"axis_name": name, "axis_vector": vector, "scalar_value": value}
            for name, vector, value in zip(names, vectors, values)
        ]}
        result = compose_opensim_spatial_transform(evaluated)
        rotation = result["rotation_matrix_3x3"]
        self.assertAlmostEqual(rotation[0][0], 0.0, places=12)
        self.assertAlmostEqual(rotation[0][1], -1.0, places=12)
        self.assertAlmostEqual(rotation[1][0], 1.0, places=12)
        self.assertAlmostEqual(rotation[1][1], 0.0, places=12)
        self.assertEqual(result["translation_vector"], [0.25, -0.5, 1.25])
        self.assertEqual(result["homogeneous_matrix_4x4"][3], [0.0, 0.0, 0.0, 1.0])
        self.assertEqual(result["rotation_composition"], "R1 * R2 * R3")
        self.assertFalse(result["frame_offsets_applied"])
        self.assertFalse(result["reverse_applied"])

    def test_custom_joint_spatial_velocity_jacobian_accumulates_axis_derivatives(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = ["0 0 1", "0 1 0", "1 0 0",
                   "1 0 0", "0 1 0", "0 0 1"]
        functions = [
            ({"type": "LinearFunction", "coefficients": [2.0, 0.0],
              "evaluator_status": "supported"}, "q0"),
            ({"type": "LinearFunction", "coefficients": [1.0, 0.0],
              "evaluator_status": "supported"}, "q1"),
            ({"type": "Constant", "value": 0.0,
              "evaluator_status": "supported"}, ""),
            ({"type": "LinearFunction", "coefficients": [3.0, 0.0],
              "evaluator_status": "supported"}, "q0"),
            ({"type": "Constant", "value": 0.0,
              "evaluator_status": "supported"}, ""),
            ({"type": "LinearFunction", "coefficients": [-2.0, 0.0],
              "evaluator_status": "supported"}, "q1"),
        ]
        axes = [{
            "name": name, "axis_raw": vector, "coordinates_raw": coordinate,
            "function_definition": function, "function_origin": "explicit",
        } for name, vector, (function, coordinate) in zip(names, vectors, functions)]
        evaluated = evaluate_spatial_transform_axes(axes, {"q0": 0.2, "q1": -0.3})
        result = compute_opensim_custom_joint_velocity_jacobian(
            evaluated, [{"name": "q0"}, {"name": "q1"}]
        )
        jacobian = result["spatial_velocity_jacobian_6xn"]
        self.assertEqual(result["column_order"], ["q0", "q1"])
        self.assertAlmostEqual(jacobian[2][0], 2.0)
        self.assertAlmostEqual(jacobian[0][1], -math.sin(0.4))
        self.assertAlmostEqual(jacobian[1][1], math.cos(0.4))
        self.assertAlmostEqual(jacobian[3][0], 3.0)
        self.assertAlmostEqual(jacobian[5][1], -2.0)
        self.assertEqual(result["speed_convention"], "coordinate_rates")

        def transform_at(q0, q1):
            evaluated_at = evaluate_spatial_transform_axes(
                axes, {"q0": q0, "q1": q1}
            )
            return compose_opensim_spatial_transform(evaluated_at)

        epsilon = 1e-6
        current = transform_at(0.2, -0.3)
        for column, (q0, q1) in enumerate(((0.2 + epsilon, -0.3),
                                           (0.2, -0.3 + epsilon))):
            plus = transform_at(q0, q1)
            q0_minus, q1_minus = (
                (0.2 - epsilon, -0.3) if column == 0
                else (0.2, -0.3 - epsilon)
            )
            minus = transform_at(q0_minus, q1_minus)
            rotation_derivative = [
                [(plus["rotation_matrix_3x3"][row][k]
                  - minus["rotation_matrix_3x3"][row][k]) / (2 * epsilon)
                 for k in range(3)]
                for row in range(3)
            ]
            rotation_transpose = [
                [current["rotation_matrix_3x3"][k][column_index]
                 for k in range(3)]
                for column_index in range(3)
            ]
            omega_matrix = [
                [sum(rotation_derivative[row][k] * rotation_transpose[k][column_index]
                     for k in range(3))
                 for column_index in range(3)]
                for row in range(3)
            ]
            angular = [
                (omega_matrix[2][1] - omega_matrix[1][2]) / 2.0,
                (omega_matrix[0][2] - omega_matrix[2][0]) / 2.0,
                (omega_matrix[1][0] - omega_matrix[0][1]) / 2.0,
            ]
            linear = [
                (plus["translation_vector"][row]
                 - minus["translation_vector"][row]) / (2 * epsilon)
                for row in range(3)
            ]
            for row in range(3):
                self.assertAlmostEqual(jacobian[row][column], angular[row], places=6)
                self.assertAlmostEqual(jacobian[row + 3][column], linear[row], places=6)

    def test_custom_joint_acceleration_bias_matches_directional_jacobian_derivative(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = ["0 0 1", "0 1 0", "1 0 0",
                   "1 0 0", "0 1 0", "0 0 1"]
        functions = [
            ({"type": "LinearFunction", "coefficients": [1.0, 0.0],
              "evaluator_status": "supported"}, "q0"),
            ({"type": "LinearFunction", "coefficients": [1.0, 0.0],
              "evaluator_status": "supported"}, "q1"),
            ({"type": "Constant", "value": 0.0,
              "evaluator_status": "supported"}, ""),
            ({"type": "LinearFunction", "coefficients": [2.0, 0.0],
              "evaluator_status": "supported"}, "q0"),
            ({"type": "Constant", "value": 0.0,
              "evaluator_status": "supported"}, ""),
            ({"type": "LinearFunction", "coefficients": [-1.0, 0.0],
              "evaluator_status": "supported"}, "q1"),
        ]
        axes = [{
            "name": name, "axis_raw": vector, "coordinates_raw": coordinate,
            "function_definition": function, "function_origin": "explicit",
        } for name, vector, (function, coordinate) in zip(names, vectors, functions)]
        q = {"q0": 0.2, "q1": -0.3}
        qdot = {"q0": 0.7, "q1": -0.4}
        qddot = {"q0": 0.5, "q1": 0.25}
        coordinates = [{"name": "q0"}, {"name": "q1"}]
        result = compute_opensim_custom_joint_acceleration_kinematics(
            axes, q, qdot, qddot, coordinates, finite_difference_step=1e-5
        )
        self.assertEqual(result["acceleration_mapping"],
                         "spatial_acceleration = J*qddot + Jdot*qdot")
        self.assertEqual(result["jacobian_time_derivative_method"],
                         "centered_directional_finite_difference")
        self.assertTrue(any(abs(value) > 1e-5
                            for row in result["jacobian_time_derivative_6xn"]
                            for value in row))
        jacobian = result["spatial_velocity_jacobian_6xn"]
        expected = [
            sum(jacobian[row][i] * [qddot["q0"], qddot["q1"]][i]
                for i in range(2)) + result["spatial_acceleration_bias_6"][row]
            for row in range(6)
        ]
        for actual, wanted in zip(result["spatial_acceleration_6"], expected):
            self.assertAlmostEqual(actual, wanted, places=10)

        # Independent trajectory-level check: d/dt(J(q(t))*qdot(t)).
        trajectory_step = 2e-5
        def spatial_velocity_at(time):
            q_at = {
                name: q[name] + time * qdot[name] + 0.5 * time * time * qddot[name]
                for name in q
            }
            qdot_at = {
                name: qdot[name] + time * qddot[name] for name in qdot
            }
            evaluated_at = evaluate_spatial_transform_axes(axes, q_at)
            jacobian_at = compute_opensim_custom_joint_velocity_jacobian(
                evaluated_at, coordinates
            )["spatial_velocity_jacobian_6xn"]
            return [
                sum(jacobian_at[row][column] * [qdot_at["q0"], qdot_at["q1"]][column]
                    for column in range(2))
                for row in range(6)
            ]
        velocity_plus = spatial_velocity_at(trajectory_step)
        velocity_minus = spatial_velocity_at(-trajectory_step)
        acceleration_fd = [
            (velocity_plus[row] - velocity_minus[row]) / (2.0 * trajectory_step)
            for row in range(6)
        ]
        for actual, wanted in zip(result["spatial_acceleration_6"], acceleration_fd):
            self.assertAlmostEqual(actual, wanted, places=5)

    def test_custom_joint_acceleration_kinematics_rejects_missing_or_invalid_inputs(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = ["0 0 1", "0 1 0", "1 0 0",
                   "1 0 0", "0 1 0", "0 0 1"]
        axes = [{
            "name": name, "axis_raw": vector, "coordinates_raw": "",
            "function_definition": {"type": "Constant", "value": 0.0,
                                    "evaluator_status": "supported"},
        } for name, vector in zip(names, vectors)]
        coordinates = [{"name": "q0"}]
        with self.assertRaisesRegex(ValueError, "必须为正"):
            compute_opensim_custom_joint_acceleration_kinematics(
                axes, {"q0": 0.0}, {"q0": 0.0}, {"q0": 0.0},
                coordinates, finite_difference_step=0.0
            )
        with self.assertRaisesRegex(ValueError, "完全一致"):
            compute_opensim_custom_joint_acceleration_kinematics(
                axes, {"q0": 0.0}, {}, {"q0": 0.0}, coordinates
            )

    def test_custom_joint_jacobian_rejects_coordinate_outside_joint(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = ["0 0 1", "0 1 0", "1 0 0",
                   "1 0 0", "0 1 0", "0 0 1"]
        axes = [{
            "name": name, "axis_raw": vector, "coordinates_raw": "external_q",
            "function_definition": {
                "type": "LinearFunction", "coefficients": [1.0, 0.0],
                "evaluator_status": "supported",
            },
        } for name, vector in zip(names, vectors)]
        evaluated = evaluate_spatial_transform_axes(axes, {"external_q": 0.2})
        with self.assertRaisesRegex(ValueError, "不属于该 CustomJoint"):
            compute_opensim_custom_joint_velocity_jacobian(
                evaluated, [{"name": "local_q"}]
            )

    def test_spatial_transform_rotation_uses_ordered_noncommuting_axis_product(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
                   [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        values = [math.pi / 2.0, math.pi / 2.0, 0.0, 0.0, 0.0, 0.0]
        result = compose_opensim_spatial_transform({"axes": [
            {"axis_name": name, "axis_vector": vector, "scalar_value": value}
            for name, vector, value in zip(names, vectors, values)
        ]})
        expected = [[0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
        for row in range(3):
            for column in range(3):
                self.assertAlmostEqual(
                    result["rotation_matrix_3x3"][row][column],
                    expected[row][column], places=12,
                )

    def test_spatial_transform_composition_rejects_wrong_order_and_invalid_axes(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        evaluated = {"axes": [
            {"axis_name": name, "axis_vector": [1.0, 0.0, 0.0], "scalar_value": 0.0}
            for name in names
        ]}
        evaluated["axes"][0]["axis_vector"] = [2.0, 0.0, 0.0]
        with self.assertRaisesRegex(ValueError, "单位向量"):
            compose_opensim_spatial_transform(evaluated)
        evaluated["axes"][0]["axis_vector"] = [1.0, 0.0, 0.0]
        evaluated["axes"][0]["axis_name"] = "rotation2"
        with self.assertRaisesRegex(ValueError, "顺序"):
            compose_opensim_spatial_transform(evaluated)

    def test_evaluates_six_spatial_transform_axis_scalars_in_fixed_order(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = ["0 0 1", "0 1 0", "1 0 0",
                   "1 0 0", "0 1 0", "0 0 1"]
        axes = [{
            "name": name,
            "axis_raw": vector,
            "coordinates_raw": "q",
            "function_definition": {
                "type": "LinearFunction", "coefficients": [2.0, 0.1],
                "evaluator_status": "supported",
            },
            "function_origin": "explicit",
        } for name, vector in zip(names, vectors)]
        result = evaluate_spatial_transform_axes(axes, {"q": 0.2})
        self.assertEqual(result["axis_order"], names)
        self.assertEqual([item["scalar_value"] for item in result["axes"]],
                         [0.5] * 6)
        self.assertEqual(result["execution"], "evaluated_six_axis_scalars_only")
        self.assertEqual(result["matrix_composition"], "not_implemented")

    def test_evaluates_implicit_constructor_axes_as_zero_components(self):
        result = evaluate_spatial_transform_axes([], {})
        self.assertEqual(len(result["axes"]), 6)
        self.assertEqual([item["scalar_value"] for item in result["axes"]],
                         [0.0] * 6)
        self.assertEqual(result["axes"][0]["axis_vector"], [1.0, 0.0, 0.0])
        self.assertEqual(result["axes"][5]["axis_vector"], [0.0, 0.0, 1.0])

    def test_spatial_transform_layout_requires_six_unique_named_axes(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        axes = [{"name": name, "axis_raw": "1 0 0"} for name in names]
        result = validate_spatial_transform_layout(axes)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["actual_axis_order"], names)
        self.assertEqual(result["transform_composition"], "not_implemented")

        missing = validate_spatial_transform_layout(axes[:-1])
        self.assertEqual(missing["status"], "passed")
        self.assertEqual(missing["defaulted_axes"][0]["name"], "translation3")
        self.assertEqual(missing["defaulted_axes"][0]["axis"], [0.0, 0.0, 1.0])
        self.assertEqual(missing["defaulted_axes"][0]["origin"], "opensim_constructor_default")

        duplicate = validate_spatial_transform_layout(axes + [axes[0]])
        self.assertIn("spatial_axis_duplicate",
                      {issue["code"] for issue in duplicate["issues"]})

    def test_spatial_transform_layout_rejects_nonunit_and_nonfinite_axis_vectors(self):
        axes = [{"name": "rotation1", "axis_raw": "0 0 2"},
                {"name": "rotation2", "axis_raw": "0 nan 1"}]
        result = validate_spatial_transform_layout(axes)
        codes = {issue["code"] for issue in result["issues"]}
        self.assertIn("spatial_axis_non_unit_vector", codes)
        self.assertIn("spatial_axis_invalid_vector", codes)

    def test_opensim_implicit_transform_axis_function_defaults(self):
        linear, linear_origin = resolve_transform_axis_function(None, "knee_angle")
        self.assertEqual(linear["type"], "LinearFunction")
        self.assertEqual(linear["coefficients"], [1.0, 0.0])
        self.assertEqual(linear_origin, "opensim_implicit_linear_default")
        constant, constant_origin = resolve_transform_axis_function(None, "")
        self.assertEqual(constant, {
            "type": "Constant", "value": 0.0, "evaluator_status": "supported"
        })
        self.assertEqual(constant_origin, "opensim_implicit_constant_default")
        unresolved, origin = resolve_transform_axis_function(None, "q1 q2")
        self.assertIsNone(unresolved)
        self.assertEqual(origin, "missing_function_with_multiple_coordinates")

    def test_evaluates_linear_and_constant_transform_axis_components(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><CustomJoint name="joint_a">
          <socket_parent_frame>/ground</socket_parent_frame>
          <socket_child_frame>/bodyset/pelvis</socket_child_frame>
          <coordinates><Coordinate name="q"><motion_type>rotational</motion_type></Coordinate></coordinates>
          <SpatialTransform>
            <rotation1><TransformAxis name="rotation1"><coordinates>q</coordinates>
              <axis>0 0 1</axis><function><LinearFunction><coefficients>2 0.5</coefficients></LinearFunction></function>
            </TransformAxis></rotation1>
            <rotation2><TransformAxis name="rotation2"><coordinates></coordinates>
              <axis>0 1 0</axis><function><Constant><value>0.25</value></Constant></function>
            </TransformAxis></rotation2>
          </SpatialTransform>
        </CustomJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        axes = {axis["name"]: axis for axis in structure["joints"][0]["spatial_transform_axes"]}
        linear = evaluate_transform_axis(axes["rotation1"], {"q": 0.5})
        self.assertAlmostEqual(linear["scalar_value"], 1.5)
        self.assertEqual(linear["vector_component"], [0.0, 0.0, 1.5])
        self.assertEqual(linear["execution"], "evaluated_single_axis_only")
        constant = evaluate_transform_axis(axes["rotation2"], {})
        self.assertAlmostEqual(constant["scalar_value"], 0.25)
        self.assertEqual(constant["vector_component"], [0.0, 0.25, 0.0])
        self.assertEqual(constant["joint_transform_composition"], "not_implemented")

    def test_transform_axis_evaluation_rejects_missing_coordinate_and_nonunit_axis(self):
        axis = {
            "name": "rotation1", "output_unit": "radian", "coordinates_raw": "q",
            "axis_raw": "0 0 1",
            "function_definition": {"type": "LinearFunction", "coefficients": [1.0, 0.0],
                                    "evaluator_status": "supported"},
        }
        with self.assertRaisesRegex(ValueError, "缺少 Coordinate"):
            evaluate_transform_axis(axis, {})
        axis["axis_raw"] = "0 0 2"
        with self.assertRaisesRegex(ValueError, "单位向量"):
            evaluate_transform_axis(axis, {"q": 1.0})

    def test_transform_axis_evaluation_rejects_unsupported_function(self):
        axis = {"function_definition": {"type": "NaturalCubicSpline",
                                        "evaluator_status": "unsupported_requires_opensim_runtime"}}
        with self.assertRaisesRegex(ValueError, "OpenSim 运行时"):
            evaluate_transform_axis(axis, {})

    def test_unclamped_coordinate_can_exceed_declared_range_without_silent_clamping(self):
        coordinate = {"clamped": False, "locked": False, "range": [-1.0, 1.0]}
        result = validate_coordinate_state(coordinate, 1.5)
        self.assertEqual(result["value"], 1.5)
        self.assertFalse(result["range_enforced"])
        self.assertEqual(result["execution"], "validated_without_clamping")

    def test_clamped_coordinate_rejects_out_of_range_value(self):
        coordinate = {"clamped": True, "locked": False, "range": [-1.0, 1.0]}
        with self.assertRaisesRegex(ValueError, "超出 clamped range"):
            validate_coordinate_state(coordinate, 1.5)

    def test_locked_coordinate_requires_its_default_value(self):
        coordinate = {"clamped": False, "locked": True, "default_value": 0.25}
        self.assertTrue(validate_coordinate_state(coordinate, 0.25)["locked"])
        with self.assertRaisesRegex(ValueError, "锁定 Coordinate"):
            validate_coordinate_state(coordinate, 0.5)
        with self.assertRaisesRegex(ValueError, "缺少可验证的 default_value"):
            validate_coordinate_state({"locked": True}, 0.0)

    def test_coordinate_defaults_ranges_and_control_flags_are_parsed(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><PinJoint name="joint_a">
          <socket_parent_frame>/ground</socket_parent_frame>
          <socket_child_frame>/bodyset/pelvis</socket_child_frame>
          <coordinates><Coordinate name="q">
            <motion_type>rotational</motion_type><default_value>0.5</default_value>
            <default_speed_value>-0.2</default_speed_value><range>-1.0 1.0</range>
            <clamped>true</clamped><locked>false</locked>
          </Coordinate></coordinates>
        </PinJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        coordinate = structure["joints"][0]["coordinates"][0]
        self.assertEqual(coordinate["default_value"], 0.5)
        self.assertEqual(coordinate["default_speed_value"], -0.2)
        self.assertEqual(coordinate["range"], [-1.0, 1.0])
        self.assertIs(coordinate["clamped"], True)
        self.assertIs(coordinate["locked"], False)
        self.assertEqual(coordinate["validation_issues"], [])
        self.assertEqual(structure["structure_audit"]["status"], "passed")

    def test_coordinate_default_outside_valid_range_is_an_audit_error(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><PinJoint name="joint_a">
          <socket_parent_frame>/ground</socket_parent_frame>
          <socket_child_frame>/bodyset/pelvis</socket_child_frame>
          <coordinates><Coordinate name="q">
            <default_value>1.5</default_value><range>-1 1</range><clamped>true</clamped>
          </Coordinate></coordinates>
        </PinJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        self.assertEqual(structure["structure_audit"]["status"], "errors")
        self.assertTrue(any("超出显式 range" in issue["detail"]
                            for issue in structure["structure_audit"]["issues"]))

    def test_coordinate_invalid_range_default_and_boolean_are_audit_errors(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><PinJoint name="joint_a">
          <socket_parent_frame>/ground</socket_parent_frame>
          <socket_child_frame>/bodyset/pelvis</socket_child_frame>
          <coordinates><Coordinate name="q">
            <default_value>2</default_value><range>1 -1</range>
            <clamped>sometimes</clamped>
          </Coordinate></coordinates>
        </PinJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        self.assertEqual(structure["structure_audit"]["status"], "errors")
        codes = {issue["code"] for issue in structure["structure_audit"]["issues"]}
        self.assertIn("coordinate_value_invalid", codes)

    def test_coordinate_units_follow_motion_type_and_documented_default(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><CustomJoint name="joint_a">
          <socket_parent_frame>/ground</socket_parent_frame>
          <socket_child_frame>/bodyset/pelvis</socket_child_frame>
          <coordinates>
            <Coordinate name="rotation_q"><motion_type>rotational</motion_type></Coordinate>
            <Coordinate name="translation_q"><motion_type>translational</motion_type></Coordinate>
            <Coordinate name="legacy_q"></Coordinate>
          </coordinates>
          <SpatialTransform>
            <rotation1><TransformAxis name="rotation1"><coordinates>rotation_q</coordinates>
              <axis>0 0 1</axis><function><LinearFunction><coefficients>1 0</coefficients></LinearFunction></function>
            </TransformAxis></rotation1>
            <translation1><TransformAxis name="translation1"><coordinates>translation_q</coordinates>
              <axis>1 0 0</axis><function><LinearFunction><coefficients>1 0</coefficients></LinearFunction></function>
            </TransformAxis></translation1>
          </SpatialTransform>
        </CustomJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        coordinates = {item["name"]: item for item in structure["joints"][0]["coordinates"]}
        self.assertEqual(coordinates["rotation_q"]["value_unit"], "radian")
        self.assertEqual(coordinates["rotation_q"]["speed_unit"], "radian_per_second")
        self.assertEqual(coordinates["translation_q"]["value_unit"], "meter")
        self.assertEqual(coordinates["translation_q"]["speed_unit"], "meter_per_second")
        self.assertEqual(coordinates["legacy_q"]["value_unit"], "radian")
        self.assertTrue(coordinates["legacy_q"]["motion_type_defaulted"])
        axes = {item["name"]: item for item in structure["joints"][0]["spatial_transform_axes"]}
        self.assertEqual(axes["rotation1"]["output_unit"], "radian")
        self.assertEqual(axes["translation1"]["output_unit"], "meter")
        self.assertEqual(structure["structure_audit"]["status"], "passed")

    def test_structure_audit_reports_unresolved_body_and_transform_coordinate(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><CustomJoint name="hip_r">
          <socket_parent_frame>/bodyset/pelvis</socket_parent_frame>
          <socket_child_frame>/bodyset/missing_femur</socket_child_frame>
          <SpatialTransform><rotation1><TransformAxis name="rotation1">
            <coordinates>missing_coordinate</coordinates><axis>0 0 1</axis>
            <function><LinearFunction><coefficients>1 0</coefficients></LinearFunction></function>
          </TransformAxis></rotation1></SpatialTransform>
        </CustomJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            structure = parse_opensim_structure(write_model(xml, directory))
        audit = structure["structure_audit"]
        self.assertEqual(audit["status"], "errors")
        self.assertEqual(audit["error_count"], 2)
        codes = {issue["code"] for issue in audit["issues"]}
        self.assertIn("body_socket_unresolved", codes)
        self.assertIn("transform_coordinate_unresolved", codes)
        self.assertEqual(structure["review_status"], "candidate")

    def test_cli_returns_nonzero_but_keeps_diagnostic_json_on_structure_errors(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><PinJoint name="root_joint">
        <socket_parent_frame>/ground</socket_parent_frame>
        <socket_child_frame>/bodyset/missing</socket_child_frame>
        </PinJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            model = write_model(xml, directory)
            profile_path = Path(directory) / "profile.json"
            structure_path = Path(directory) / "structure.json"
            args = [
                "--model", str(model), "--output", str(profile_path),
                "--structure-output", str(structure_path),
                "--reference-population", "待核验",
                "--source-title", "Test dataset", "--source-author", "Test author",
                "--source-version", "1", "--source-url", "https://example.org/data",
                "--license", "Test license", "--sample-description", "Test sample",
            ]
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 3)
            self.assertTrue(profile_path.exists())
            self.assertTrue(structure_path.exists())
            self.assertEqual(json.loads(structure_path.read_text(encoding="utf-8"))
                             ["structure_audit"]["status"], "errors")

    def test_cli_writes_structure_json_with_real_newline(self):
        xml = """<OpenSimDocument><Model>
        <BodySet><objects><Body name="pelvis"><mass>10</mass>
        <mass_center>0 0 0</mass_center><inertia>1 2 2.5 0 0 0</inertia>
        </Body></objects></BodySet>
        <JointSet><objects><PinJoint name="root_joint">
        <socket_parent_frame>/ground</socket_parent_frame>
        <socket_child_frame>/bodyset/pelvis</socket_child_frame>
        </PinJoint></objects></JointSet></Model></OpenSimDocument>"""
        with tempfile.TemporaryDirectory() as directory:
            model = write_model(xml, directory)
            profile_path = Path(directory) / "profile.json"
            structure_path = Path(directory) / "structure.json"
            args = [
                "--model", str(model), "--output", str(profile_path),
                "--structure-output", str(structure_path),
                "--reference-population", "待核验",
                "--source-title", "Test dataset", "--source-author", "Test author",
                "--source-version", "1", "--source-url", "https://example.org/data",
                "--license", "Test license", "--sample-description", "Test sample",
            ]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
            raw = structure_path.read_bytes()
            self.assertTrue(raw.endswith(b"\n"))
            self.assertFalse(raw.endswith(b"\\n"))
            self.assertEqual(json.loads(raw)["joint_count"], 1)

    def test_accepts_small_but_physical_inertia_scale(self):
        validate_inertia([1e-8, 1e-8, 1e-8, 0, 0, 0], "finger")
        with self.assertRaisesRegex(ValueError, "正定"):
            validate_inertia([1e-8, 1e-8, 1e-8, 2e-8, 0, 0], "bad")

    def test_polynomial_function_evaluates_value_and_first_derivative(self):
        function = ET.fromstring(
            "<PolynomialFunction><coefficients>2 3 4</coefficients></PolynomialFunction>"
        )
        definition = parse_function_definition(function)
        self.assertEqual(definition["coefficient_order"], "descending_power")
        axis = {
            "name": "translation1",
            "function_definition": definition,
            "coordinates_raw": "knee_angle",
            "axis_raw": "1 0 0",
            "output_unit": "meter",
        }
        result = evaluate_transform_axis(axis, {"knee_angle": 2.0})
        self.assertAlmostEqual(result["scalar_value"], 18.0)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 11.0)

    def test_polynomial_function_rejects_missing_empty_and_non_finite_coefficients(self):
        for xml in (
            "<PolynomialFunction />",
            "<PolynomialFunction><coefficients> </coefficients></PolynomialFunction>",
            "<PolynomialFunction><coefficients>1 nan 2</coefficients></PolynomialFunction>",
        ):
            with self.subTest(xml=xml):
                with self.assertRaises(ValueError):
                    parse_function_definition(ET.fromstring(xml))

    def test_multiplier_function_parses_namespaced_nested_function(self):
        function = ET.fromstring(
            '<MultiplierFunction xmlns="urn:opensim"><scale>2</scale><function>'
            '<LinearFunction><coefficients>3 1</coefficients></LinearFunction>'
            '</function></MultiplierFunction>'
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        result = evaluate_transform_axis(axis, {"q": 2.0})
        self.assertAlmostEqual(result["scalar_value"], 14.0)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 6.0)

    def test_multiplier_function_scales_polynomial_second_derivative(self):
        function = ET.fromstring(
            "<MultiplierFunction><scale>2</scale><function>"
            "<PolynomialFunction><coefficients>2 3 4</coefficients></PolynomialFunction>"
            "</function></MultiplierFunction>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        result = evaluate_transform_axis(axis, {"q": 0.5})
        self.assertAlmostEqual(result["scalar_value"], 12.0)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 10.0)
        self.assertAlmostEqual(result["second_derivative_wrt_coordinate"], 8.0)

    def test_multivariate_polynomial_matches_opensim_coefficient_order_and_gradient(self):
        function = ET.fromstring(
            "<MultivariatePolynomialFunction><coefficients>1 2 3 4 5 6</coefficients>"
            "<dimension>2</dimension><order>2</order></MultivariatePolynomialFunction>"
        )
        axis = {
            "name": "rotation1", "axis_raw": "0 0 1",
            "coordinates_raw": "x y",
            "function_definition": parse_function_definition(function),
        }
        result = evaluate_transform_axis(axis, {"x": 2.0, "y": 3.0})
        self.assertAlmostEqual(result["scalar_value"], 96.0)
        self.assertEqual(result["derivatives_wrt_coordinates"], {"x": 43.0, "y": 30.0})
        self.assertAlmostEqual(result["second_derivatives_wrt_coordinates"]["x"]["x"], 12.0)
        self.assertAlmostEqual(result["second_derivatives_wrt_coordinates"]["x"]["y"], 5.0)
        self.assertAlmostEqual(result["second_derivatives_wrt_coordinates"]["y"]["y"], 6.0)

    def test_multivariate_polynomial_gradient_drives_custom_joint_jacobian(self):
        names = ["rotation1", "rotation2", "rotation3",
                 "translation1", "translation2", "translation3"]
        vectors = ["0 0 1", "0 1 0", "1 0 0",
                   "1 0 0", "0 1 0", "0 0 1"]
        multi = parse_function_definition(ET.fromstring(
            "<MultivariatePolynomialFunction><coefficients>0 2 3</coefficients>"
            "<dimension>2</dimension><order>1</order></MultivariatePolynomialFunction>"
        ))
        axes = [{
            "name": name, "axis_raw": vector,
            "coordinates_raw": "q0 q1" if index == 0 else "",
            "function_definition": multi if index == 0 else {
                "type": "Constant", "value": 0.0, "evaluator_status": "supported"
            },
        } for index, (name, vector) in enumerate(zip(names, vectors))]
        evaluated = evaluate_spatial_transform_axes(axes, {"q0": 0.1, "q1": 0.2})
        result = compute_opensim_custom_joint_velocity_jacobian(
            evaluated, [{"name": "q0"}, {"name": "q1"}]
        )
        jacobian = result["spatial_velocity_jacobian_6xn"]
        self.assertAlmostEqual(jacobian[2][0], 3.0)
        self.assertAlmostEqual(jacobian[2][1], 2.0)

    def test_step_function_matches_simtk_quintic_rising_and_derivatives(self):
        function = ET.fromstring(
            "<StepFunction><transition_start_time>1</transition_start_time>"
            "<transition_end_time>3</transition_end_time><start_value>2</start_value>"
            "<end_value>6</end_value></StepFunction>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        middle = evaluate_transform_axis(axis, {"q": 2.0})
        before = evaluate_transform_axis(axis, {"q": 0.0})
        after = evaluate_transform_axis(axis, {"q": 4.0})
        self.assertAlmostEqual(middle["scalar_value"], 4.0)
        self.assertAlmostEqual(middle["derivative_wrt_coordinate"], 3.75)
        self.assertAlmostEqual(middle["second_derivative_wrt_coordinate"], 0.0)
        self.assertAlmostEqual(before["scalar_value"], 2.0)
        self.assertAlmostEqual(after["scalar_value"], 6.0)
        self.assertAlmostEqual(before["derivative_wrt_coordinate"], 0.0)

    def test_step_function_supports_descending_transition_interval(self):
        function = ET.fromstring(
            "<StepFunction><transition_start_time>3</transition_start_time>"
            "<transition_end_time>1</transition_end_time><start_value>6</start_value>"
            "<end_value>2</end_value></StepFunction>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        middle = evaluate_transform_axis(axis, {"q": 2.0})
        self.assertAlmostEqual(middle["scalar_value"], 4.0)
        self.assertAlmostEqual(middle["derivative_wrt_coordinate"], 3.75)

    def test_step_function_defaults_and_rejects_invalid_interval(self):
        default = parse_function_definition(ET.fromstring("<StepFunction />"))
        self.assertEqual(default["transition_start_time"], 0.99)
        self.assertEqual(default["transition_end_time"], 1.01)
        with self.assertRaises(ValueError):
            parse_function_definition(
                ET.fromstring(
                    "<StepFunction><transition_start_time>2</transition_start_time>"
                    "<transition_end_time>2</transition_end_time></StepFunction>"
                )
            )

    def test_piecewise_constant_function_uses_steps_and_clamps_boundaries(self):
        function = ET.fromstring(
            "<PiecewiseConstantFunction><x>0 1 2</x><y>4 7 9</y></PiecewiseConstantFunction>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        below = evaluate_transform_axis(axis, {"q": -1.0})
        left = evaluate_transform_axis(axis, {"q": 0.5})
        knot = evaluate_transform_axis(axis, {"q": 1.0})
        above = evaluate_transform_axis(axis, {"q": 3.0})
        self.assertAlmostEqual(below["scalar_value"], 4.0)
        self.assertAlmostEqual(left["scalar_value"], 4.0)
        self.assertAlmostEqual(knot["scalar_value"], 7.0)
        self.assertAlmostEqual(above["scalar_value"], 9.0)
        self.assertAlmostEqual(knot["derivative_wrt_coordinate"], 0.0)
        self.assertAlmostEqual(knot["second_derivative_wrt_coordinate"], 0.0)

    def test_piecewise_constant_function_rejects_invalid_data(self):
        invalid = (
            "<PiecewiseConstantFunction><x>0</x><y>1</y></PiecewiseConstantFunction>",
            "<PiecewiseConstantFunction><x>0 1</x><y>1</y></PiecewiseConstantFunction>",
            "<PiecewiseConstantFunction><x>0 1 1</x><y>0 1 2</y></PiecewiseConstantFunction>",
            "<PiecewiseConstantFunction><x>0 inf</x><y>0 1</y></PiecewiseConstantFunction>",
        )
        for xml in invalid:
            with self.subTest(xml=xml):
                with self.assertRaises(ValueError):
                    parse_function_definition(ET.fromstring(xml))

    def test_piecewise_linear_function_interpolates_and_extrapolates(self):
        function = ET.fromstring(
            "<PiecewiseLinearFunction><x>0 1 2</x><y>0 2 3</y></PiecewiseLinearFunction>"
        )
        definition = parse_function_definition(function)
        axis = {
            "name": "translation1",
            "function_definition": definition,
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        middle = evaluate_transform_axis(axis, {"q": 1.5})
        below = evaluate_transform_axis(axis, {"q": -1.0})
        above = evaluate_transform_axis(axis, {"q": 3.0})
        self.assertAlmostEqual(middle["scalar_value"], 2.5)
        self.assertAlmostEqual(middle["derivative_wrt_coordinate"], 1.0)
        self.assertAlmostEqual(middle["second_derivative_wrt_coordinate"], 0.0)
        self.assertAlmostEqual(below["scalar_value"], -2.0)
        self.assertAlmostEqual(above["scalar_value"], 4.0)

    def test_piecewise_linear_function_matches_opensim_duplicate_knot_rule(self):
        function = ET.fromstring(
            "<PiecewiseLinearFunction><x>0 1 1 2</x><y>0 1 3 4</y></PiecewiseLinearFunction>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        at_duplicate = evaluate_transform_axis(axis, {"q": 1.0})
        self.assertAlmostEqual(at_duplicate["scalar_value"], 3.0)
        self.assertAlmostEqual(at_duplicate["derivative_wrt_coordinate"], 1.0)

    def test_piecewise_linear_function_rejects_invalid_data(self):
        invalid = (
            "<PiecewiseLinearFunction><x>0</x><y>1</y></PiecewiseLinearFunction>",
            "<PiecewiseLinearFunction><x>0 1</x><y>1</y></PiecewiseLinearFunction>",
            "<PiecewiseLinearFunction><x>0 2 1</x><y>0 1 2</y></PiecewiseLinearFunction>",
            "<PiecewiseLinearFunction><x>0 nan</x><y>0 1</y></PiecewiseLinearFunction>",
        )
        for xml in invalid:
            with self.subTest(xml=xml):
                with self.assertRaises(ValueError):
                    parse_function_definition(ET.fromstring(xml))

    def test_simm_spline_four_point_end_conditions_match_opensim_algorithm(self):
        # 固定回归值按上游 OpenSim SimmSpline.cpp 的四节点系数求解流程计算。
        function = ET.fromstring(
            "<SimmSpline><x>0 1 2 3</x><y>0 1 0 2</y></SimmSpline>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        first = evaluate_transform_axis(axis, {"q": 0.5})
        last = evaluate_transform_axis(axis, {"q": 2.8})
        self.assertAlmostEqual(first["scalar_value"], 1.0625, places=10)
        self.assertAlmostEqual(
            first["derivative_wrt_coordinate"], 0.791666666666667, places=10
        )
        self.assertAlmostEqual(first["second_derivative_wrt_coordinate"], -4.5, places=10)
        self.assertAlmostEqual(last["scalar_value"], 1.12, places=10)
        self.assertAlmostEqual(
            last["derivative_wrt_coordinate"], 3.666666666666666, places=10
        )

    def test_simm_spline_interpolates_knots_and_interior_with_first_derivative(self):
        function = ET.fromstring(
            "<SimmSpline><x>0 1 2</x><y>0 1 0</y></SimmSpline>"
        )
        definition = parse_function_definition(function)
        self.assertEqual(definition["interpolation"], "opensim_simm_cubic")
        axis = {
            "name": "translation1",
            "function_definition": definition,
            "coordinates_raw": "knee_angle",
            "axis_raw": "1 0 0",
        }
        at_first = evaluate_transform_axis(axis, {"knee_angle": 0.0})
        at_middle = evaluate_transform_axis(axis, {"knee_angle": 1.0})
        at_last = evaluate_transform_axis(axis, {"knee_angle": 2.0})
        inside = evaluate_transform_axis(axis, {"knee_angle": 0.5})
        self.assertAlmostEqual(at_first["scalar_value"], 0.0)
        self.assertAlmostEqual(at_middle["scalar_value"], 1.0)
        self.assertAlmostEqual(at_last["scalar_value"], 0.0)
        self.assertAlmostEqual(inside["scalar_value"], 0.75)
        self.assertAlmostEqual(inside["derivative_wrt_coordinate"], 1.0)
        self.assertAlmostEqual(inside["second_derivative_wrt_coordinate"], -2.0)

    def test_simm_spline_uses_opensim_minimum_interval_length(self):
        function = ET.fromstring(
            "<SimmSpline><x>0 0.00000001</x><y>0 1</y></SimmSpline>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        result = evaluate_transform_axis(axis, {"q": 0.000000005})
        self.assertAlmostEqual(result["scalar_value"], 0.05, places=10)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 1e7, places=5)

    def test_simm_spline_extrapolates_linearly_with_endpoint_slope(self):
        function = ET.fromstring(
            "<SimmSpline><x>0 1</x><y>2 4</y></SimmSpline>"
        )
        definition = parse_function_definition(function)
        axis = {
            "name": "translation1",
            "function_definition": definition,
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        below = evaluate_transform_axis(axis, {"q": -2.0})
        above = evaluate_transform_axis(axis, {"q": 3.0})
        self.assertAlmostEqual(below["scalar_value"], -2.0)
        self.assertAlmostEqual(above["scalar_value"], 8.0)
        self.assertAlmostEqual(below["derivative_wrt_coordinate"], 2.0)
        self.assertAlmostEqual(above["derivative_wrt_coordinate"], 2.0)

    def test_simm_spline_validates_nodes_and_finite_values(self):
        invalid = (
            "<SimmSpline><x>0</x><y>1</y></SimmSpline>",
            "<SimmSpline><x>0 1</x><y>1</y></SimmSpline>",
            "<SimmSpline><x>0 0</x><y>1 2</y></SimmSpline>",
            "<SimmSpline><x>0 nan</x><y>1 2</y></SimmSpline>",
            "<SimmSpline><x>0 1</x><y>1 inf</y></SimmSpline>",
        )
        for xml in invalid:
            with self.subTest(xml=xml):
                with self.assertRaises(ValueError):
                    parse_function_definition(ET.fromstring(xml))

    def test_simm_spline_can_be_nested_in_multiplier_function(self):
        function = ET.fromstring(
            "<MultiplierFunction><scale>1.5</scale><function>"
            "<SimmSpline><x>0 1</x><y>2 4</y></SimmSpline>"
            "</function></MultiplierFunction>"
        )
        axis = {
            "name": "translation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q",
            "axis_raw": "1 0 0",
        }
        result = evaluate_transform_axis(axis, {"q": 0.5})
        self.assertAlmostEqual(result["scalar_value"], 4.5)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 3.0)
        self.assertAlmostEqual(result["second_derivative_wrt_coordinate"], 0.0)

    def test_multiplier_function_scales_nested_polynomial_value_and_derivative(self):
        function = ET.fromstring(
            "<MultiplierFunction><scale>2.5</scale><function>"
            "<PolynomialFunction><coefficients>2 3 4</coefficients></PolynomialFunction>"
            "</function></MultiplierFunction>"
        )
        definition = parse_function_definition(function)
        self.assertEqual(definition["type"], "MultiplierFunction")
        self.assertEqual(definition["evaluator_status"], "supported")
        axis = {
            "name": "translation1",
            "function_definition": definition,
            "coordinates_raw": "knee_angle",
            "axis_raw": "1 0 0",
            "output_unit": "meter",
        }
        result = evaluate_transform_axis(axis, {"knee_angle": 2.0})
        self.assertAlmostEqual(result["scalar_value"], 45.0)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 27.5)

    def test_multiplier_function_defaults_scale_to_one(self):
        function = ET.fromstring(
            "<MultiplierFunction><function><LinearFunction>"
            "<coefficients>3 1</coefficients></LinearFunction></function></MultiplierFunction>"
        )
        definition = parse_function_definition(function)
        self.assertEqual(definition["scale"], 1.0)
        axis = {
            "name": "rotation1",
            "function_definition": definition,
            "coordinates_raw": "q",
            "axis_raw": "0 0 1",
        }
        result = evaluate_transform_axis(axis, {"q": 2.0})
        self.assertAlmostEqual(result["scalar_value"], 7.0)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 3.0)

    def test_multiplier_function_supports_nested_constant_without_coordinate(self):
        function = ET.fromstring(
            "<MultiplierFunction><scale>4</scale><function>"
            "<Constant><value>1.25</value></Constant></function></MultiplierFunction>"
        )
        definition = parse_function_definition(function)
        axis = {
            "name": "translation3",
            "function_definition": definition,
            "coordinates_raw": "",
            "axis_raw": "0 0 1",
        }
        result = evaluate_transform_axis(axis, {})
        self.assertAlmostEqual(result["scalar_value"], 5.0)
        self.assertAlmostEqual(result["derivative_wrt_coordinate"], 0.0)

    def test_multiplier_function_rejects_invalid_scale_or_nested_function_count(self):
        for xml in (
            "<MultiplierFunction><scale>nan</scale><function><Constant><value>1</value>"
            "</Constant></function></MultiplierFunction>",
            "<MultiplierFunction><function /></MultiplierFunction>",
            "<MultiplierFunction><function><Constant><value>1</value></Constant>"
            "<Constant><value>2</value></Constant></function></MultiplierFunction>",
        ):
            with self.subTest(xml=xml):
                with self.assertRaises(ValueError):
                    parse_function_definition(ET.fromstring(xml))

    def test_polynomial_function_requires_exactly_one_coordinate(self):
        function = ET.fromstring(
            "<PolynomialFunction><coefficients>1 0</coefficients></PolynomialFunction>"
        )
        axis = {
            "name": "rotation1",
            "function_definition": parse_function_definition(function),
            "coordinates_raw": "q1 q2",
            "axis_raw": "0 0 1",
        }
        with self.assertRaisesRegex(ValueError, "函数维度要求 1 个"):
            evaluate_transform_axis(axis, {"q1": 1.0, "q2": 2.0})


if __name__ == "__main__":
    unittest.main()
