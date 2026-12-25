"""Unit tests for the dependency-free GLB human asset auditor."""
from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from tools.audit_human_glb import audit, load_glb


def make_glb(document: dict) -> bytes:
    payload = json.dumps(document, separators=(",", ":")).encode("utf-8")
    payload += b" " * ((4 - len(payload) % 4) % 4)
    total_length = 12 + 8 + len(payload)
    return (
        struct.pack("<4sII", b"glTF", 2, total_length)
        + struct.pack("<II", len(payload), 0x4E4F534A)
        + payload
    )


def human_document() -> dict:
    joints = [{"name": f"joint_{index}"} for index in range(127)]
    return {
        "asset": {"version": "2.0", "generator": "My-Digital-Life test fixture"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "HumanRoot", "children": list(range(1, 128)), "mesh": 0, "skin": 0}] + joints,
        "skins": [{"name": "HumanRig", "skeleton": 0, "joints": list(range(1, 128))}],
        "meshes": [{
            "name": "HumanMesh",
            "extras": {"targetNames": ["smile", "blink_left", "blink_right"]},
            "primitives": [{
                "attributes": {"POSITION": 0},
                "targets": [
                    {"POSITION": 1},
                    {"POSITION": 2},
                    {"POSITION": 3},
                ],
            }],
        }],
        "accessors": [{"count": 1, "type": "VEC3"} for _ in range(4)],
        "animations": [{"name": name, "samplers": [{"input": 0, "output": 1, "interpolation": "LINEAR"}], "channels": [{"sampler": 0, "target": {"node": 1, "path": "rotation"}}]} for name in ("idle", "walk")],
    }


class HumanGlbAuditTests(unittest.TestCase):
    def write_fixture(self, data: bytes, directory: str, name: str = "human.glb") -> Path:
        path = Path(directory) / name
        path.write_bytes(data)
        return path

    def test_valid_human_glb_reports_rig_animation_and_morphs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(human_document()), directory)
            report = audit(path, min_joints=100, require_animation=True,
                           require_morph_targets=True)

        self.assertTrue(report["passed"])
        self.assertEqual(report["summary"]["max_joint_count"], 127)
        self.assertEqual(report["summary"]["animation_names"], ["idle", "walk"])
        self.assertEqual(report["summary"]["morph_target_count"], 3)
        self.assertEqual(report["summary"]["morph_target_names"],
                         ["smile", "blink_left", "blink_right"])

    def test_rest_pose_can_pass_without_animation_requirement(self) -> None:
        document = human_document()
        document["animations"] = []
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=100, require_animation=False,
                           require_morph_targets=True)
        self.assertTrue(report["passed"])

    def test_missing_animation_fails_when_required(self) -> None:
        document = human_document()
        document["animations"] = []
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=100, require_animation=True,
                           require_morph_targets=False)
        self.assertFalse(report["passed"])
        self.assertFalse(next(item for item in report["checks"]
                              if item["name"] == "has_animation")["passed"])

    def test_missing_skin_fails(self) -> None:
        document = human_document()
        document["skins"] = []
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False,
                           require_morph_targets=False)
        self.assertFalse(report["passed"])

    def test_invalid_magic_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(b"BAD!" + struct.pack("<II", 2, 20) + b"12345678", directory)
            report = audit(path, min_joints=1, require_animation=False,
                           require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("Invalid GLB magic", report["error"])

    def test_declared_length_mismatch_is_rejected(self) -> None:
        data = bytearray(make_glb(human_document()))
        struct.pack_into("<I", data, 8, len(data) + 4)
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(bytes(data), directory)
            report = audit(path, min_joints=1, require_animation=False,
                           require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("Container length mismatch", report["error"])

    def test_loader_rejects_non_glb_version(self) -> None:
        data = bytearray(make_glb(human_document()))
        struct.pack_into("<I", data, 4, 1)
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(bytes(data), directory)
            with self.assertRaisesRegex(ValueError, "Unsupported GLB version"):
                load_glb(path)

    def test_malformed_nodes_array_returns_audit_error(self) -> None:
        document = human_document()
        document["nodes"] = {"not": "an array"}
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False,
                           require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("nodes' must be an array", report["error"])

    def test_malformed_skin_item_returns_audit_error(self) -> None:
        document = human_document()
        document["skins"] = ["not-an-object"]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False,
                           require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("Every item in glTF 'skins' must be an object", report["error"])

    def test_malformed_morph_targets_returns_audit_error(self) -> None:
        document = human_document()
        document["meshes"][0]["primitives"][0]["targets"] = {"smile": 1}
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False,
                           require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("targets must be an array", report["error"])


    def test_rejects_skin_joint_out_of_range(self) -> None:
        document = human_document()
        document["skins"][0]["joints"][0] = 999
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("skins[0].joints", report["error"])

    def test_rejects_duplicate_skin_joints(self) -> None:
        document = human_document()
        document["skins"][0]["joints"][1] = document["skins"][0]["joints"][0]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("duplicate node indices", report["error"])

    def test_rejects_node_skin_without_mesh(self) -> None:
        document = human_document()
        del document["nodes"][0]["mesh"]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("skin but has no mesh", report["error"])

    def test_rejects_node_hierarchy_cycle(self) -> None:
        document = human_document()
        document["nodes"][1]["children"] = [0]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("cycle", report["error"])

    def test_rejects_animation_target_out_of_range(self) -> None:
        document = human_document()
        document["animations"][0]["channels"][0]["target"]["node"] = 500
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("target.node", report["error"])

    def test_rejects_invalid_animation_sampler_reference(self) -> None:
        document = human_document()
        document["animations"][0]["channels"][0]["sampler"] = 5
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("channels[0].sampler", report["error"])

    def test_rejects_embedded_buffer_without_bin_chunk(self) -> None:
        document = human_document()
        document["buffers"] = [{"byteLength": 8}]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("requires a GLB BIN chunk", report["error"])

    def test_rejects_buffer_view_outside_declared_buffer(self) -> None:
        document = human_document()
        document["buffers"] = [{"uri": "external.bin", "byteLength": 8}]
        document["bufferViews"] = [{"buffer": 0, "byteOffset": 4, "byteLength": 8}]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_fixture(make_glb(document), directory)
            report = audit(path, min_joints=1, require_animation=False, require_morph_targets=False)
        self.assertFalse(report["valid_glb"])
        self.assertIn("extends beyond its buffer", report["error"])

if __name__ == "__main__":
    unittest.main()
