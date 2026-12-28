import json, tempfile, unittest
from pathlib import Path
try:
    import mujoco
except ImportError:
    mujoco = None
from tools.export_mujoco_trajectory import MujocoTrajectoryExportError, export_mujoco_trajectory, main

@unittest.skipUnless(mujoco is not None, "需要安装固定版本 MuJoCo Python 绑定")
class MujocoTrajectoryExportTests(unittest.TestCase):
    def write(self, root: Path, name: str, content: str) -> Path:
        path = root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_exports_keyframed_body_joint_and_contact_trajectory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", """<mujoco><option timestep="0.002"/>
              <worldbody><body name="root" pos="0 0 1"><freejoint name="root_free"/>
                <geom name="root_geom" type="sphere" size="0.1" mass="1"/>
                <body name="child" pos="0.1 0 0"><geom type="sphere" size="0.05" mass="0.1"/></body>
              </body></worldbody><keyframe><key name="init" qpos="0 0 1 1 0 0 0"/></keyframe>
            </mujoco>""")
            result = export_mujoco_trajectory(model, steps=5, frame_stride=2)
            self.assertEqual(result["frame_count"], 4)
            self.assertEqual(result["initialization"]["method"], "first_keyframe")
            self.assertEqual(result["joint_layout"][0]["name"], "root_free")
            self.assertEqual(result["joint_layout"][0]["body_name"], "root")
            self.assertEqual(result["joint_layout"][0]["type"], "free")
            self.assertEqual(len(result["joint_layout"][0]["axis_local"]), 3)
            self.assertEqual(result["joint_layout"][0]["limited"], False)
            self.assertEqual(result["frames"][0]["qpos"][2], 1)
            self.assertEqual(len(result["frames"][0]["body_world_poses"]), 3)
            world_layout = result["body_layout"][0]
            self.assertEqual(world_layout["name"], "world")
            self.assertEqual(world_layout["parent_index"], -1)
            self.assertIsNone(world_layout["parent_name"])
            world_local = result["frames"][0]["body_local_poses"][0]
            self.assertEqual(world_local["parent_index"], -1)
            self.assertIsNone(world_local["parent_name"])
            child_layout = next(body for body in result["body_layout"] if body["name"] == "child")
            self.assertEqual(child_layout["parent_name"], "root")
            self.assertEqual(child_layout["joint_names"], [])
            child_local = next(body for body in result["frames"][0]["body_local_poses"] if body["name"] == "child")
            self.assertAlmostEqual(child_local["position_m"][0], 0.1, places=7)
            self.assertAlmostEqual(child_local["position_m"][1], 0.0, places=7)
            self.assertAlmostEqual(child_local["position_m"][2], 0.0, places=7)
            self.assertEqual(result["control_source"], "zero_control_default")
            self.assertEqual(result["mapping_status"], "not_mapped_to_mhr")
            self.assertEqual(result["frames"][-1]["time_seconds"], 0.01)

    def test_accepts_valid_constant_controls_and_rejects_bad_control_vectors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "actuated.xml", """<mujoco><worldbody>
              <body pos="0 0 1"><joint name="hinge" type="hinge"/>
                <geom type="sphere" size="0.1" mass="1"/></body></worldbody>
              <actuator><motor joint="hinge" ctrllimited="true" ctrlrange="-1 1"/></actuator>
            </mujoco>""")
            control = root / "control.json"
            control.write_text(json.dumps({"mode": "constant", "ctrl": [0.5]}), encoding="utf-8")
            result = export_mujoco_trajectory(model, steps=2, control_file=control)
            self.assertEqual(result["control_source"], "user_constant_control_file")
            self.assertEqual(result["frames"][-1]["ctrl"], [0.5])
            control.write_text(json.dumps({"mode": "constant", "ctrl": [2.0]}), encoding="utf-8")
            with self.assertRaisesRegex(MujocoTrajectoryExportError, "超出限位"):
                export_mujoco_trajectory(model, steps=2, control_file=control)
            control.write_text(json.dumps({"mode": "constant", "ctrl": []}), encoding="utf-8")
            with self.assertRaisesRegex(MujocoTrajectoryExportError, "维度"):
                export_mujoco_trajectory(model, steps=2, control_file=control)

    def test_rejects_bad_per_step_control_count_and_invalid_steps(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", "<mujoco><worldbody/></mujoco>")
            control = root / "control.json"
            control.write_text(json.dumps({"mode": "per_step", "frames": []}), encoding="utf-8")
            with self.assertRaisesRegex(MujocoTrajectoryExportError, "数量"):
                export_mujoco_trajectory(model, steps=2, control_file=control)
            with self.assertRaisesRegex(MujocoTrajectoryExportError, "仿真步数"):
                export_mujoco_trajectory(model, steps=0)

    def test_cli_writes_machine_readable_trajectory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = self.write(root, "model.xml", "<mujoco><worldbody/></mujoco>")
            output = root / "trajectory.json"
            self.assertEqual(main([str(model), "--steps", "2", "--frame-stride", "1", "--output", str(output)]), 0)
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(result["frame_count"], 3)

if __name__ == "__main__":
    unittest.main()
