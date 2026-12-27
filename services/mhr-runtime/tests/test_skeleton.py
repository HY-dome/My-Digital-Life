import unittest

import numpy as np

from mhr_runtime.skeleton import serialize_skeleton_state


class SkeletonSerializationTests(unittest.TestCase):
    def test_serializes_global_joint_state_and_units(self):
        state = np.array([[
            [100.0, 200.0, 300.0, 0.0, 0.0, 0.0, 2.0, 1.0],
            [0.0, 50.0, 0.0, 0.0, 0.0, 0.0, 4.0, 0.5],
        ]], dtype=np.float32)
        result = serialize_skeleton_state(
            state, ["root", "child"], np.array([-1, 0], dtype=np.int32)
        )
        self.assertEqual(result["space"], "global")
        self.assertEqual(result["quaternion_order"], "xyzw")
        self.assertEqual(result["joint_count"], 2)
        self.assertEqual(result["joints"][0]["global_position_m"], [1.0, 2.0, 3.0])
        self.assertEqual(result["joints"][0]["global_rotation_xyzw"], [0.0, 0.0, 0.0, 1.0])
        self.assertEqual(result["joints"][1]["parent_index"], 0)
        self.assertEqual(result["joints"][1]["global_scale"], 0.5)

    def test_rejects_unexpected_shape(self):
        with self.assertRaises(ValueError):
            serialize_skeleton_state(np.zeros((1, 2, 7)), ["a", "b"], np.array([-1, 0]))

    def test_rejects_name_or_parent_mismatch(self):
        with self.assertRaises(ValueError):
            serialize_skeleton_state(np.zeros((1, 2, 8)), ["root"], np.array([-1, 0]))
        with self.assertRaises(ValueError):
            serialize_skeleton_state(np.zeros((1, 2, 8)), ["root", "child"], np.array([-1]))

    def test_rejects_non_finite_state(self):
        state = np.zeros((1, 1, 8), dtype=np.float32)
        state[0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            serialize_skeleton_state(state, ["root"], np.array([-1]))

    def test_rejects_invalid_quaternion(self):
        state = np.zeros((1, 1, 8), dtype=np.float32)
        with self.assertRaises(ValueError):
            serialize_skeleton_state(state, ["root"], np.array([-1]))


    def test_rejects_parent_index_out_of_range(self):
        parents = np.array([-1, 2], dtype=np.int32)
        with self.assertRaisesRegex(ValueError, "invalid parent index"):
            serialize_skeleton_state(
                np.tile([0, 0, 0, 0, 0, 0, 1, 1], (1, 2, 1)),
                ["root", "child"], parents
            )

    def test_rejects_multiple_roots(self):
        with self.assertRaisesRegex(ValueError, "exactly one root"):
            serialize_skeleton_state(
                np.tile([0, 0, 0, 0, 0, 0, 1, 1], (1, 2, 1)),
                ["root_a", "root_b"], np.array([-1, -1], dtype=np.int32)
            )

    def test_rejects_cyclic_parent_hierarchy(self):
        with self.assertRaisesRegex(ValueError, "contains a cycle"):
            serialize_skeleton_state(
                np.tile([0, 0, 0, 0, 0, 0, 1, 1], (1, 3, 1)),
                ["root", "a", "b"], np.array([-1, 2, 1], dtype=np.int32)
            )

    def test_rejects_self_parent(self):
        with self.assertRaisesRegex(ValueError, "invalid parent index"):
            serialize_skeleton_state(
                np.tile([0, 0, 0, 0, 0, 0, 1, 1], (1, 2, 1)),
                ["root", "child"], np.array([-1, 1], dtype=np.int32)
            )

    def test_rejects_non_positive_joint_scale(self):
        state = np.tile([0, 0, 0, 0, 0, 0, 1, 1], (1, 2, 1)).astype(np.float32)
        state[0, 1, 7] = 0.0
        with self.assertRaisesRegex(ValueError, "invalid uniform scale"):
            serialize_skeleton_state(
                state, ["root", "child"], np.array([-1, 0], dtype=np.int32)
            )


if __name__ == "__main__":
    unittest.main()
