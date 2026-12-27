import json
import tempfile
import unittest
from pathlib import Path

from tools.import_mujoco_model_manifest import (
    MjcfManifestError,
    build_mjcf_manifest,
    main,
)


class MujocoModelManifestTests(unittest.TestCase):
    def write(self, root: Path, relative: str, content: str) -> Path:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_recursively_counts_mjcf_components_and_muscle_actuators(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", """<mujoco model="fixture">
              <worldbody><body name="root"><freejoint name="root_free"/>
                <joint name="hip"/><geom name="body_geom"/><site name="origin"/>
              </body></worldbody>
              <include file="muscle/actuators.xml"/>
              <include file="assets/meshes.xml"/>
              <default class="muscle"><muscle/></default>
              <equality><joint name="hip_constraint" joint1="root" joint2="root"/></equality>
            </mujoco>""")
            self.write(root, "muscle/actuators.xml", """<mujoco><actuator>
              <general name="hip_flexor" class="muscle"/>
              <general name="motor" class="motor"/>
            </actuator><tendon><spatial name="hip_tendon"/></tendon></mujoco>""")
            self.write(root, "assets/meshes.xml", """<mujoco><asset>
              <mesh name="pelvis" file="pelvis.stl"/>
            </asset></mujoco>""")
            result = build_mjcf_manifest(model)
            self.assertEqual(result["model_name"], "fixture")
            self.assertEqual(result["include_file_count"], 2)
            self.assertEqual(result["totals"]["bodies"], 1)
            self.assertEqual(result["totals"]["joints"], 2)
            self.assertEqual(result["totals"]["muscle_actuators"], 1)
            self.assertEqual(result["totals"]["equality_constraints"], 1)
            self.assertEqual(result["totals"]["tendon_elements"], 1)
            self.assertEqual(result["totals"]["meshes"], 1)
            self.assertEqual(result["execution"], "not_executed")

    def test_rejects_path_traversal_and_absolute_include_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", '<mujoco><include file="../outside.xml"/></mujoco>')
            with self.assertRaisesRegex(MjcfManifestError, "目录穿越"):
                build_mjcf_manifest(model)
            model.write_text('<mujoco><include file="/tmp/outside.xml"/></mujoco>', encoding="utf-8")
            with self.assertRaisesRegex(MjcfManifestError, "目录穿越"):
                build_mjcf_manifest(model)

    def test_rejects_include_cycles_and_missing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "a.xml", '<mujoco><include file="b.xml"/></mujoco>')
            self.write(root, "b.xml", '<mujoco><include file="a.xml"/></mujoco>')
            with self.assertRaisesRegex(MjcfManifestError, "include 循环"):
                build_mjcf_manifest(model)
            model.write_text('<mujoco><include file="missing.xml"/></mujoco>', encoding="utf-8")
            with self.assertRaisesRegex(MjcfManifestError, "不存在"):
                build_mjcf_manifest(model)

    def test_nested_includes_resolve_from_the_top_level_model_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", '<mujoco><include file="nested/parts.xml"/></mujoco>')
            self.write(root, "nested/parts.xml", '<mujoco><include file="shared.xml"/></mujoco>')
            self.write(root, "shared.xml", '<mujoco><body name="root_relative_part"/></mujoco>')
            result = build_mjcf_manifest(model)
            self.assertEqual(result["include_file_count"], 2)
            self.assertEqual(result["totals"]["bodies"], 1)
            self.assertEqual(
                {entry["path"] for entry in result["files"]},
                {"model.xml", "nested/parts.xml", "shared.xml"}
            )

    def test_deduplicates_repeated_include_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", """<mujoco>
              <include file="parts.xml"/><include file="parts.xml"/>
            </mujoco>""")
            self.write(root, "parts.xml", '<mujoco><body name="torso"/></mujoco>')
            result = build_mjcf_manifest(model)
            self.assertEqual(result["include_file_count"], 1)
            self.assertEqual(result["totals"]["bodies"], 1)

    def test_rejects_invalid_xml_root_and_supports_json_cli_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "bad.xml", "<not_mujoco/>")
            with self.assertRaisesRegex(MjcfManifestError, "根元素"):
                build_mjcf_manifest(model)
            valid = self.write(root, "valid.xml", '<mujoco model="cli"><worldbody/></mujoco>')
            output = root / "manifest.json"
            self.assertEqual(main([str(valid), "--output", str(output)]), 0)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(data["model_name"], "cli")


if __name__ == "__main__":
    unittest.main()
