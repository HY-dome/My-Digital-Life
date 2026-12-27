import unittest

from tools.export_glb_rig_reference import extract_skin_rig


def gltf_document():
    return {
        "nodes": [
            {"name": "root", "children": [1]},
            {"name": "helper", "translation": [0, 1, 0], "children": [2]},
            {"name": "spine", "translation": [0, 1, 0], "children": [3]},
            {"name": "head", "translation": [0, 1, 0]},
        ],
        "skins": [{"name": "humanoid", "joints": [0, 2, 3]}],
    }


class GlbRigReferenceTests(unittest.TestCase):
    def test_extracts_skin_joint_hierarchy_and_folds_helper_nodes(self):
        rig = extract_skin_rig(gltf_document())
        self.assertEqual(rig["joint_count"] if "joint_count" in rig else len(rig["joints"]), 3)
        self.assertEqual([joint["name"] for joint in rig["joints"]], ["root", "spine", "head"])
        self.assertEqual([joint["parentIndex"] for joint in rig["joints"]], [-1, 0, 1])
        self.assertEqual(rig["joints"][1]["position"], [0.0, 2.0, 0.0])
        self.assertEqual(rig["joints"][2]["position"], [0.0, 1.0, 0.0])

    def test_accepts_non_topological_skin_joint_order(self):
        document = gltf_document()
        document["skins"][0]["joints"] = [3, 0, 2]
        rig = extract_skin_rig(document)
        self.assertEqual([joint["name"] for joint in rig["joints"]], ["head", "root", "spine"])
        self.assertEqual([joint["parentIndex"] for joint in rig["joints"]], [2, -1, 1])

    def test_rejects_multiple_roots(self):
        document = gltf_document()
        document["nodes"][2]["children"] = []
        document["skins"][0]["joints"] = [0, 3]
        with self.assertRaisesRegex(RuntimeError, "只有一个根"):
            extract_skin_rig(document)

    def test_rejects_duplicate_parent_references(self):
        document = gltf_document()
        document["nodes"][0]["children"] = [1, 2]
        document["nodes"][1]["children"] = [2]
        with self.assertRaisesRegex(RuntimeError, "多个父节点"):
            extract_skin_rig(document)


    def test_rejects_non_affine_node_matrix(self):
        document = {
            "nodes": [
                {"name": "root", "matrix": [
                    1, 0, 0, 0,
                    0, 1, 0, 0,
                    0, 0, 1, 0.1,
                    0, 0, 0, 1
                ]}
            ],
            "skins": [{"joints": [0]}],
        }
        with self.assertRaisesRegex(RuntimeError, "仿射"):
            extract_skin_rig(document)

    def test_rejects_shear_in_joint_relative_transform(self):
        document = {
            "nodes": [
                {"name": "root", "children": [1]},
                {"name": "child", "matrix": [
                    1, 0, 0, 0,
                    0.5, 1, 0, 0,
                    0, 0, 1, 0,
                    0, 1, 0, 1
                ]},
            ],
            "skins": [{"joints": [0, 1]}],
        }
        with self.assertRaisesRegex(RuntimeError, "剪切"):
            extract_skin_rig(document)


if __name__ == "__main__":
    unittest.main()
