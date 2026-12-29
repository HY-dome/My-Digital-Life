"""Offline contract tests for the MHR HTTP acceptance validator."""
import base64
import io
import math
import struct
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from verify_mhr_runtime_http import validate_deform, validate_health, validate_topology
import verify_mhr_motion_http as motion_http
from verify_mhr_motion_http import analyze_global_skeleton_continuity, analyze_motion, quaternion_multiply, quaternion_rotate, quaternion_to_euler_xyz, skeleton_to_local_channels, wrap_angle


class MhrHttpAcceptanceTests(unittest.TestCase):
    def test_motion_cli_resolves_path_argument_and_runs(self):
        with patch.object(motion_http, "run_motion_acceptance", return_value={"result": "comparison_completed"}), \
             patch("sys.argv", ["verify_mhr_motion_http.py", "--motion-file", "motion.json"]), \
             patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(motion_http.main(), 0)

    def setUp(self):
        self.dimensions = {"joint_count": 127, "vertex_count": 3, "triangle_count": 1}

    def _skeleton(self):
        return {
            "space": "global",
            "coordinate_units": "meters",
            "quaternion_order": "xyzw",
            "joint_count": 127,
            "joints": [{
                "index": index,
                "name": f"joint_{index}",
                "parent_index": -1 if index == 0 else index - 1,
                "global_position_m": [0.0, 0.0, 0.0],
                "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                "global_scale": 1.0,
            } for index in range(127)],
        }

    def test_health_requires_ready_and_expected_rig_dimensions(self):
        payload = {"status": "ready", "ready": True, "service": "mhr-runtime", **self.dimensions}
        self.assertEqual(validate_health(payload), self.dimensions)
        payload["ready"] = False
        with self.assertRaisesRegex(ValueError, "not ready"):
            validate_health(payload)

    def test_topology_checks_index_encoding_and_bounds(self):
        raw = struct.pack("<III", 0, 1, 2)
        payload = {"encoding": "base64-uint32-little-endian", "vertex_count": 3,
                   "triangle_count": 1, "index_count": 3,
                   "indices": base64.b64encode(raw).decode("ascii")}
        self.assertEqual(validate_topology(payload, self.dimensions), raw)
        payload["indices"] = base64.b64encode(struct.pack("<III", 0, 1, 3)).decode("ascii")
        with self.assertRaisesRegex(ValueError, "out-of-range"):
            validate_topology(payload, self.dimensions)

    def test_deform_checks_vertices_and_127_joint_skeleton(self):
        raw = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        payload = {"coordinate_units": "meters", "encoding": "base64-float32-little-endian",
                   "vertex_count": 3, "components_per_vertex": 3,
                   "vertices": base64.b64encode(raw).decode("ascii"), "skeleton": self._skeleton()}
        vertices, skeleton = validate_deform(payload, self.dimensions)
        self.assertEqual(vertices, raw)
        self.assertEqual(len(skeleton["joints"]), 127)
        payload["skeleton"]["joints"][12]["global_rotation_xyzw"] = [0.0, 0.0, 0.0, 0.0]
        with self.assertRaisesRegex(ValueError, "not normalized"):
            validate_deform(payload, self.dimensions)

    def test_deform_rejects_parent_cycles(self):
        raw = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        skeleton = self._skeleton()
        skeleton["joints"][1]["parent_index"] = 2
        skeleton["joints"][2]["parent_index"] = 1
        payload = {"coordinate_units": "meters", "encoding": "base64-float32-little-endian",
                   "vertex_count": 3, "components_per_vertex": 3,
                   "vertices": base64.b64encode(raw).decode("ascii"), "skeleton": skeleton}
        with self.assertRaisesRegex(ValueError, "cycle"):
            validate_deform(payload, self.dimensions)


class MhrMotionHttpTests(unittest.TestCase):
    def test_quaternion_rotation_and_euler_conversion(self):
        half = math.sqrt(0.5)
        q = [0.0, 0.0, half, half]
        self.assertAlmostEqual(quaternion_rotate(q, [1.0, 0.0, 0.0])[0], 0.0, places=7)
        self.assertAlmostEqual(quaternion_rotate(q, [1.0, 0.0, 0.0])[1], 1.0, places=7)
        euler = quaternion_to_euler_xyz(q)
        self.assertAlmostEqual(euler[2], math.pi / 2, places=7)
        self.assertAlmostEqual(wrap_angle(-math.pi - 0.1), math.pi - 0.1, places=7)
        self.assertEqual(quaternion_multiply(q, [0.0, 0.0, 0.0, 1.0]), q)

    def test_global_skeleton_is_converted_to_parent_local_transforms(self):
        half = math.sqrt(0.5)
        skeleton = {
            "joints": [
                {"index": 0, "parent_index": -1, "global_position_m": [1, 0, 0],
                 "global_rotation_xyzw": [0, 0, half, half], "global_scale": 2},
                {"index": 1, "parent_index": 0, "global_position_m": [1, 2, 0],
                 "global_rotation_xyzw": [0, 0, half, half], "global_scale": 4},
            ]
        }
        local = skeleton_to_local_channels(skeleton)
        self.assertAlmostEqual(local[1]["translation_x"], 1.0, places=7)
        self.assertAlmostEqual(local[1]["translation_y"], 0.0, places=7)
        self.assertAlmostEqual(local[1]["log2_scale"], 1.0, places=7)
        self.assertAlmostEqual(local[1]["rotation_euler_z"], 0.0, places=7)

    def test_global_skeleton_continuity_uses_real_timestamps_and_quaternion_shortest_path(self):
        half = math.sqrt(0.5)
        joints = [{"index": index, "name": f"joint_{index}",
                   "parent_index": -1 if index == 0 else index - 1} for index in range(127)]
        skeletons = []
        for index, (x, angle) in enumerate(((0.0, 0.0), (1.0, math.pi / 2), (2.0, math.pi))):
            rotation = [0.0, 0.0, math.sin(angle / 2), math.cos(angle / 2)]
            if index == 2:
                rotation = [-value for value in rotation]
            skeletons.append({"joints": [{
                "index": joint_index,
                "name": f"joint_{joint_index}",
                "parent_index": -1 if joint_index == 0 else joint_index - 1,
                "global_position_m": [x, 0.0, 0.0],
                "global_rotation_xyzw": rotation,
            } for joint_index in range(127)]})
        report = analyze_global_skeleton_continuity(skeletons, [0, 1000, 2000], joints)
        root = report["per_joint"][0]
        self.assertAlmostEqual(root["global_translation"]["velocity_m_per_s"]["rms"], 1.0)
        self.assertAlmostEqual(root["global_translation"]["acceleration_m_per_s2"]["max"], 0.0)
        self.assertAlmostEqual(root["global_rotation"]["angular_velocity_rad_per_s"]["rms"], math.pi / 2)
        self.assertEqual(root["global_rotation"]["quaternion_sign_equivalent_transitions"], 1)
        self.assertEqual(report["interpretation"],
                         "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation")

    def test_global_angular_acceleration_detects_rotation_axis_change(self):
        half = math.sqrt(0.5)
        orientations = [
            [0.0, 0.0, 0.0, 1.0],
            [0.0, 0.0, half, half],
            [0.5, -0.5, 0.5, 0.5],
        ]
        skeletons = [{"joints": [{
            "index": joint_index, "name": f"joint_{joint_index}",
            "parent_index": -1 if joint_index == 0 else joint_index - 1,
            "global_position_m": [0.0, 0.0, 0.0],
            "global_rotation_xyzw": orientation,
        } for joint_index in range(127)]} for orientation in orientations]
        rig = [{"index": index, "name": f"joint_{index}",
                "parent_index": -1 if index == 0 else index - 1} for index in range(127)]
        report = analyze_global_skeleton_continuity(skeletons, [0, 1000, 2000], rig)
        rotation = report["per_joint"][0]["global_rotation"]
        self.assertAlmostEqual(rotation["angular_velocity_rad_per_s"]["max"], math.pi / 2)
        self.assertGreater(rotation["angular_acceleration_rad_per_s2"]["max"], 2.2)
    def test_projection_is_compared_to_observed_local_deltas(self):
        frames = [
            {"timeMs": 0, "modelParameters": [0.0]},
            {"timeMs": 100, "modelParameters": [0.5]},
        ]
        metadata = [{"index": 0, "joint_influences": [{
            "joint": "root", "channels": [{"channel": "translation_x", "coefficient": 2.0}]
        }]}]
        joints = [{"index": 0, "name": "root"}]
        observed = [
            [{"translation_x": 1.0, "translation_y": 0.0, "translation_z": 0.0,
              "rotation_euler_x": 0.0, "rotation_euler_y": 0.0, "rotation_euler_z": 0.0, "log2_scale": 0.0}],
            [{"translation_x": 2.0, "translation_y": 0.0, "translation_z": 0.0,
              "rotation_euler_x": 0.0, "rotation_euler_y": 0.0, "rotation_euler_z": 0.0, "log2_scale": 0.0}],
        ]
        report = analyze_motion(frames, metadata, joints, observed)
        self.assertEqual(report["verification"], "real_runtime_observation_completed")
        self.assertAlmostEqual(report["unit_metrics"]["meters"]["rmse"], 0.0)
        self.assertEqual(report["unit_metrics"]["meters"]["worst_channels"][0]["channel"], "translation_x")


if __name__ == "__main__":
    unittest.main()
