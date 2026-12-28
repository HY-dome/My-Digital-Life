import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from tools.export_mhr_rig_inventory import (
    RigInventoryError,
    export_inventory,
    validate_rig_metadata,
)


def make_metadata():
    joints = []
    count = 127
    children = [[] for _ in range(count)]
    parents = [-1] + [index - 1 for index in range(1, count)]
    for index, parent in enumerate(parents):
        if parent >= 0:
            children[parent].append(index)
    depths = list(range(count))
    subtree_counts = [count - index for index in range(count)]
    for index in range(count):
        parent = parents[index]
        joints.append({
            "index": index,
            "name": f"joint_{index}",
            "parent_index": parent,
            "parent_name": f"joint_{parent}" if parent >= 0 else None,
            "child_indices": children[index],
            "child_count": len(children[index]),
            "is_leaf": not children[index],
            "depth": depths[index],
            "subtree_joint_count": subtree_counts[index],
        })
    return {
        "model_family": "MHR v1.2.2",
        "rig_skeleton_available": True,
        "rig_joint_count": count,
        "rig_joints": joints,
    }


class MhrRigInventoryExportTests(unittest.TestCase):
    def test_validates_exact_127_joint_parent_child_hierarchy(self):
        inventory = validate_rig_metadata(make_metadata())
        self.assertEqual(inventory["joint_count"], 127)
        self.assertEqual(inventory["root_index"], 0)
        self.assertEqual(inventory["rows"][0]["subtree_joint_count"], 127)
        self.assertEqual(inventory["rows"][-1]["depth"], 126)
        self.assertEqual(len(inventory["parent_child_rows"]), 126)
        self.assertEqual(inventory["rows"][0]["mapping_status"], "未映射（待人工确认）")

    def test_rejects_metadata_without_loaded_rig(self):
        metadata = make_metadata()
        metadata["rig_skeleton_available"] = False
        with self.assertRaises(RigInventoryError):
            validate_rig_metadata(metadata)

    def test_rejects_duplicate_joint_names(self):
        metadata = make_metadata()
        metadata["rig_joints"][2]["name"] = metadata["rig_joints"][1]["name"]
        with self.assertRaises(RigInventoryError):
            validate_rig_metadata(metadata)

    def test_rejects_parent_child_metadata_mismatch(self):
        metadata = make_metadata()
        metadata["rig_joints"][0]["child_indices"] = []
        with self.assertRaises(RigInventoryError):
            validate_rig_metadata(metadata)

    def test_exports_csv_xlsx_raw_json_and_explicit_unverified_report(self):
        metadata = make_metadata()
        raw = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary)
            outputs = export_inventory(
                metadata,
                raw,
                source_url="http://127.0.0.1:8892/api/v1/metadata",
                output_dir=output_dir,
            )
            with outputs["csv"].open("r", encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 127)
            self.assertEqual(rows[0]["MHR 原生关节名"], "joint_0")
            self.assertIn("未映射", rows[0]["解剖映射状态"])
            with outputs["parent_child_csv"].open("r", encoding="utf-8-sig", newline="") as stream:
                relations = list(csv.DictReader(stream))
            self.assertEqual(len(relations), 126)
            self.assertTrue(zipfile.is_zipfile(outputs["xlsx"]))
            with zipfile.ZipFile(outputs["xlsx"]) as archive:
                self.assertIn("xl/worksheets/sheet1.xml", archive.namelist())
                self.assertIn("xl/worksheets/sheet2.xml", archive.namelist())
                self.assertIn("xl/worksheets/sheet3.xml", archive.namelist())
                workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
                self.assertEqual(len(workbook.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet")), 3)
                for worksheet_path in (
                    "xl/worksheets/sheet1.xml",
                    "xl/worksheets/sheet2.xml",
                    "xl/worksheets/sheet3.xml",
                ):
                    ElementTree.fromstring(archive.read(worksheet_path))
            self.assertEqual(outputs["raw_json"].read_bytes(), raw)
            self.assertIn("解剖学语义和跨骨架映射：未验证", outputs["report"].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
