import json, tempfile, unittest
from pathlib import Path
try:
    import mujoco
except ImportError:
    mujoco = None
from tools.validate_mujoco_model import MujocoRuntimeValidationError, main, validate_mujoco_model

@unittest.skipUnless(mujoco is not None, "需要安装固定版本 MuJoCo Python 绑定")
class MujocoRuntimeValidationTests(unittest.TestCase):
    def write_model(self, root: Path, name: str, content: str) -> Path:
        path = root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_compiles_model_initializes_forward_state_and_reports_dimensions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_model(Path(directory), "fixture.xml", """<mujoco model="runtime_fixture">
              <option timestep="0.002"/><worldbody>
                <body name="root" pos="0 0 1"><freejoint name="root_free"/>
                  <geom name="body_geom" type="sphere" size="0.1" mass="1"/>
                </body></worldbody>
              <keyframe><key name="ready" qpos="0 0 1 1 0 0 0"/></keyframe>
            </mujoco>""")
            result = validate_mujoco_model(path)
            self.assertTrue(result["compiled"])
            self.assertTrue(result["forward_dynamics_initialized"])
            self.assertTrue(result["state_is_finite"])
            self.assertEqual(result["dimensions"]["nbody"], 2)
            self.assertEqual(result["dimensions"]["njnt"], 1)
            self.assertEqual(result["dimensions"]["nq"], 7)
            self.assertEqual(result["dimensions"]["nv"], 6)
            self.assertEqual(result["simulation_steps"], 0)
            self.assertEqual(result["initialization_source"], "keyframe")
            self.assertEqual(result["keyframe_index"], 0)

    def test_runs_requested_steps_and_cli_writes_json_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.write_model(root, "fixture.xml", """<mujoco><option timestep="0.001"/>
              <worldbody><body pos="0 0 1"><freejoint/><geom type="sphere" size="0.1" mass="1"/>
              </body></worldbody></mujoco>""")
            result = validate_mujoco_model(path, steps=4)
            self.assertEqual(result["simulation_steps"], 4)
            self.assertEqual(result["initialization_source"], "model_default")
            self.assertAlmostEqual(result["simulation_time_seconds"], 0.004, places=8)
            output = root / "runtime.json"
            self.assertEqual(main([str(path), "--steps", "2", "--output", str(output)]), 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["runtime_validation"], "passed")

    def test_rejects_invalid_model_and_negative_step_count(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = self.write_model(root, "bad.xml", "<mujoco><worldbody><body></mujoco>")
            with self.assertRaises(MujocoRuntimeValidationError):
                validate_mujoco_model(bad)
            good = self.write_model(root, "good.xml", "<mujoco><worldbody/></mujoco>")
            with self.assertRaisesRegex(MujocoRuntimeValidationError, "步数"):
                validate_mujoco_model(good, steps=-1)

if __name__ == "__main__":
    unittest.main()
