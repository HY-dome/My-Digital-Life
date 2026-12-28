import math
import unittest

from tools.export_mhr_retarget_reference import validate_and_localize, validate_metadata_hierarchy


def make_skeleton():
    joints = []
    for index in range(127):
        joints.append({
            "index": index,
            "name": f"joint_{index}",
            "parent_index": -1 if index == 0 else index - 1,
            "global_position_m": [0.0, float(index), 0.0],
            "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            "global_scale": 1.0,
        })
    return {
        "space": "global",
        "coordinate_units": "meters",
        "quaternion_order": "xyzw",
        "scale_semantics": "uniform_multiplicative",
        "joint_count": 127,
        "joints": joints,
    }


class MhrRetargetReferenceExportTests(unittest.TestCase):
    def test_exports_127_joint_local_rig(self):
        rig = validate_and_localize(make_skeleton())
        self.assertEqual(len(rig["joints"]), 127)
        self.assertEqual(rig["joints"][0]["parentIndex"], -1)
        self.assertEqual(rig["joints"][1]["parentIndex"], 0)
        self.assertEqual(rig["joints"][1]["position"], [0.0, 1.0, 0.0])

    def test_converts_child_transform_relative_to_parent(self):
        skeleton = make_skeleton()
        half_sqrt = math.sqrt(0.5)
        skeleton["joints"][0]["global_position_m"] = [1.0, 0.0, 0.0]
        skeleton["joints"][0]["global_rotation_xyzw"] = [0.0, 0.0, half_sqrt, half_sqrt]
        skeleton["joints"][0]["global_scale"] = 2.0
        skeleton["joints"][1]["global_position_m"] = [1.0, 2.0, 0.0]
        skeleton["joints"][1]["global_rotation_xyzw"] = [0.0, 0.0, half_sqrt, half_sqrt]
        skeleton["joints"][1]["global_scale"] = 2.0
        rig = validate_and_localize(skeleton)
        self.assertAlmostEqual(rig["joints"][1]["position"][0], 1.0, places=7)
        self.assertAlmostEqual(rig["joints"][1]["position"][1], 0.0, places=7)
        self.assertAlmostEqual(rig["joints"][1]["quaternion"][3], 1.0, places=7)

    def test_global_local_roundtrip_covers_branching_hierarchy_and_scale(self):
        skeleton = make_skeleton()
        for index, joint in enumerate(skeleton["joints"]):
            joint["parent_index"] = -1 if index == 0 else (index - 1) // 2
            joint["global_position_m"] = [
                0.01 * index,
                0.02 * (index.bit_length() - 1),
                -0.003 * index,
            ]
            joint["global_rotation_xyzw"] = [0.0, 0.0, 0.0, 1.0]
            joint["global_scale"] = 1.0
        skeleton["joints"][0]["global_rotation_xyzw"] = [
            0.0, 0.0, math.sqrt(0.5), math.sqrt(0.5),
        ]
        skeleton["joints"][0]["global_scale"] = 1.25
        for index in range(1, 127):
            skeleton["joints"][index]["global_scale"] = 1.25
        rig = validate_and_localize(skeleton)
        result = rig["roundtrip_validation"]
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["joint_count"], 127)
        self.assertLessEqual(result["max_position_error_m"], 1e-5)
        self.assertLessEqual(result["max_rotation_error_rad"], 1e-5)
        self.assertLessEqual(result["max_scale_error"], 1e-5)
        self.assertEqual(rig["joints"][2]["parentIndex"], 0)
        self.assertEqual(rig["joints"][3]["parentIndex"], 1)

    def test_rejects_wrong_joint_count_and_duplicate_names(self):
        skeleton = make_skeleton()
        skeleton["joint_count"] = 126
        with self.assertRaisesRegex(RuntimeError, "127"):
            validate_and_localize(skeleton)
        skeleton = make_skeleton()
        skeleton["joints"][1]["name"] = skeleton["joints"][0]["name"]
        with self.assertRaisesRegex(RuntimeError, "重复"):
            validate_and_localize(skeleton)


    def test_metadata_hierarchy_must_match_neutral_deform(self):
        skeleton = make_skeleton()
        metadata = {
            "rig_skeleton_available": True,
            "rig_joint_count": 127,
            "rig_joints": [
                {
                    "index": index,
                    "name": joint["name"],
                    "parent_index": joint["parent_index"],
                    "parent_name": None if index == 0 else f"joint_{index - 1}",
                    "child_indices": [],
                    "depth": index,
                    "subtree_joint_count": 127 - index,
                }
                for index, joint in enumerate(skeleton["joints"])
            ],
        }
        hierarchy = validate_metadata_hierarchy(metadata, skeleton)
        self.assertEqual(len(hierarchy), 127)
        self.assertEqual(hierarchy[1]["parent_name"], "joint_0")
        metadata["rig_joints"][1]["parent_index"] = 9
        with self.assertRaisesRegex(RuntimeError, "hierarchy mismatch"):
            validate_metadata_hierarchy(metadata, skeleton)

    def test_rejects_hierarchy_cycle(self):
        skeleton = make_skeleton()
        skeleton["joints"][1]["parent_index"] = 2
        with self.assertRaisesRegex(RuntimeError, "循环"):
            validate_and_localize(skeleton)


if __name__ == "__main__":
    unittest.main()
