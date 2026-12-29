"""Offline contract tests for the MHR HTTP acceptance validator."""
import base64
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from verify_mhr_runtime_http import validate_deform, validate_health, validate_topology


class MhrHttpAcceptanceTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
