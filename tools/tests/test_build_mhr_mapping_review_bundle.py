import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.build_mhr_mapping_review_bundle import MappingBundleError, build_bundle


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


class MappingReviewBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        bodies = [
            {"index": 0, "name": "world", "parent_index": -1, "parent_name": None, "joint_indices": [], "joint_names": []},
            {"index": 1, "name": "pelvis", "parent_index": 0, "parent_name": "world", "joint_indices": [0, 1], "joint_names": ["pelvis_tx", "pelvis_ty"]},
            {"index": 2, "name": "femur_r", "parent_index": 1, "parent_name": "pelvis", "joint_indices": [2], "joint_names": ["hip_flexion_r"]},
        ]
        poses = [
            {"body_index": 0, "name": "world", "parent_index": -1, "parent_name": None, "position_m": [0, 0, 0], "orientation_wxyz": [1, 0, 0, 0]},
            {"body_index": 1, "name": "pelvis", "parent_index": 0, "parent_name": "world", "position_m": [0, 0, 1], "orientation_wxyz": [1, 0, 0, 0]},
            {"body_index": 2, "name": "femur_r", "parent_index": 1, "parent_name": "pelvis", "position_m": [0, -0.1, 0], "orientation_wxyz": [1, 0, 0, 0]},
        ]
        self.trajectory_path = write_json(self.root / "trajectory.json", {
            "schema_version": 1, "source_engine": "MuJoCo", "engine_version": "3.16.0",
            "source_model": "MS-Human-700.xml", "initialization": {"method": "first_keyframe", "keyframe_index": 0},
            "frame_count": 1, "body_layout": bodies,
            "joint_layout": [
                {"index": 0, "name": "pelvis_tx", "body_index": 1, "body_name": "pelvis"},
                {"index": 1, "name": "pelvis_ty", "body_index": 1, "body_name": "pelvis"},
                {"index": 2, "name": "hip_flexion_r", "body_index": 2, "body_name": "femur_r"},
            ],
            "frames": [{"frame_index": 0, "time_seconds": 0.0, "body_local_poses": poses}],
        })
        rig_joints = [{"name": "root" if i == 0 else f"joint_{i}", "parentIndex": -1 if i == 0 else 0,
                       "position": [0, 0, 0], "quaternion": [0, 0, 0, 1], "scale": [1, 1, 1]} for i in range(127)]
        self.rig_path = write_json(self.root / "mhr-rest-rig.json", {"joints": rig_joints})
        self.report_path = write_json(self.root / "export-report.json", {
            "files_sha256": {"mhr-rest-rig.json": hashlib.sha256(self.rig_path.read_bytes()).hexdigest()},
            "exported_at_utc": "2026-12-28T00:00:00+00:00", "joint_count": 127,
        })

    def tearDown(self):
        self.temp.cleanup()

    def test_builds_full_unmapped_review_bundle_with_provenance(self):
        source_model = self.root / "MS-Human-700.xml"
        source_model.write_text("<mujoco/>", encoding="utf-8")
        result = build_bundle(self.trajectory_path, self.rig_path, self.report_path,
                              "2d686957aefd5739cf4d2859a6acfd94c8f84400", source_model)
        self.assertEqual(result["source_model"]["model_file"], "MS-Human-700.xml")
        self.assertEqual(result["source_reference_pose"], "first_exported_keyframe_requires_review")
        self.assertEqual(result["source_reference_pose_details"]["initialization_method"], "first_keyframe")
        self.assertEqual(result["explicitly_unmapped_bodies"], [])
        self.assertEqual(result["source_model"]["sha256"], hashlib.sha256(source_model.read_bytes()).hexdigest())
        self.assertEqual(result["source_body_count"], 3)
        self.assertEqual(result["target_rig"]["joint_count"], 127)
        self.assertEqual(len(result["target_rig"]["joints"]), 127)
        self.assertEqual(result["target_rig"]["joints"][1]["parentIndex"], 0)
        self.assertEqual(result["target_rig"]["joints"][1]["scale"], [1.0, 1.0, 1.0])
        self.assertEqual(result["mappings"], [])
        self.assertEqual(result["source_body_inventory"][1]["jointNames"], ["pelvis_tx", "pelvis_ty"])
        self.assertEqual(result["source_body_inventory"][1]["restLocalQuaternion"], [0, 0, 0, 1])


    def test_rejects_mhr_file_hash_mismatch(self):
        tampered = json.loads(self.rig_path.read_text(encoding="utf-8"))
        tampered["joints"][0]["name"] = "tampered_joint_name"
        write_json(self.rig_path, tampered)
        with self.assertRaisesRegex(MappingBundleError, "SHA-256"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path, "2d686957aefd5739cf4d2859a6acfd94c8f84400")

    def test_rejects_source_topology_mismatch(self):
        payload = json.loads(self.trajectory_path.read_text(encoding="utf-8"))
        payload["frames"][0]["body_local_poses"][2]["parent_name"] = "world"
        write_json(self.trajectory_path, payload)
        with self.assertRaisesRegex(MappingBundleError, "拓扑"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path, "2d686957aefd5739cf4d2859a6acfd94c8f84400")

    def test_rejects_non_normalized_source_quaternion(self):
        payload = json.loads(self.trajectory_path.read_text(encoding="utf-8"))
        payload["frames"][0]["body_local_poses"][1]["orientation_wxyz"] = [2, 0, 0, 0]
        write_json(self.trajectory_path, payload)
        with self.assertRaisesRegex(MappingBundleError, "归一化"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path, "2d686957aefd5739cf4d2859a6acfd94c8f84400")

    def test_accepts_valid_mhr_hierarchy_when_parent_index_follows_child(self):
        payload = json.loads(self.rig_path.read_text(encoding="utf-8"))
        payload["joints"][1]["parentIndex"] = 2
        payload["joints"][2]["parentIndex"] = 0
        write_json(self.rig_path, payload)
        self.report_path = write_json(self.root / "export-report.json", {
            "files_sha256": {"mhr-rest-rig.json": hashlib.sha256(self.rig_path.read_bytes()).hexdigest()},
            "exported_at_utc": "2026-12-28T00:00:00+00:00", "joint_count": 127,
        })
        result = build_bundle(self.trajectory_path, self.rig_path, self.report_path,
                              "2d686957aefd5739cf4d2859a6acfd94c8f84400")
        self.assertEqual(result["target_rig"]["joints"][1]["parent_index"], 2)

    def test_rejects_non_monotonic_timestamps(self):
        payload = json.loads(self.trajectory_path.read_text(encoding="utf-8"))
        payload["frames"].append({
            "frame_index": 1,
            "time_seconds": 0.0,
            "body_local_poses": payload["frames"][0]["body_local_poses"],
        })
        payload["frame_count"] = 2
        write_json(self.trajectory_path, payload)
        with self.assertRaisesRegex(MappingBundleError, "严格递增"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path,
                         "2d686957aefd5739cf4d2859a6acfd94c8f84400")

    def test_rejects_joint_layout_body_mismatch(self):
        payload = json.loads(self.trajectory_path.read_text(encoding="utf-8"))
        payload["joint_layout"][0]["body_index"] = 2
        payload["joint_layout"][0]["body_name"] = "femur_r"
        write_json(self.trajectory_path, payload)
        with self.assertRaisesRegex(MappingBundleError, "joint_indices"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path,
                         "2d686957aefd5739cf4d2859a6acfd94c8f84400")

    def test_rejects_invalid_mhr_scale(self):
        payload = json.loads(self.rig_path.read_text(encoding="utf-8"))
        payload["joints"][5]["scale"] = [1, 0, 1]
        write_json(self.rig_path, payload)
        self.report_path = write_json(self.root / "export-report.json", {
            "files_sha256": {"mhr-rest-rig.json": hashlib.sha256(self.rig_path.read_bytes()).hexdigest()},
            "exported_at_utc": "2026-12-28T00:00:00+00:00", "joint_count": 127,
        })
        with self.assertRaisesRegex(MappingBundleError, "scale"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path,
                         "2d686957aefd5739cf4d2859a6acfd94c8f84400")

    def test_rejects_invalid_source_commit(self):
        with self.assertRaisesRegex(MappingBundleError, "40 位"):
            build_bundle(self.trajectory_path, self.rig_path, self.report_path, "bad")


if __name__ == "__main__":
    unittest.main()
