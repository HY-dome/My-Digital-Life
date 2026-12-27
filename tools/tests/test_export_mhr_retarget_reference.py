import math
import unittest

from tools.export_mhr_retarget_reference import validate_and_localize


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

    def test_rejects_wrong_joint_count_and_duplicate_names(self):
        skeleton = make_skeleton()
        skeleton["joint_count"] = 126
        with self.assertRaisesRegex(RuntimeError, "127"):
            validate_and_localize(skeleton)
        skeleton = make_skeleton()
        skeleton["joints"][1]["name"] = skeleton["joints"][0]["name"]
        with self.assertRaisesRegex(RuntimeError, "重复"):
            validate_and_localize(skeleton)

    def test_rejects_hierarchy_cycle(self):
        skeleton = make_skeleton()
        skeleton["joints"][1]["parent_index"] = 2
        with self.assertRaisesRegex(RuntimeError, "循环"):
            validate_and_localize(skeleton)


if __name__ == "__main__":
    unittest.main()
