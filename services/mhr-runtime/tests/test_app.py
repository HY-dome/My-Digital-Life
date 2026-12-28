"""Runtime adapter tests using a deterministic fake MHR model."""
import base64
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

try:
    import torch
    from schemas import DeformRequest

    entrypoint = Path(__file__).resolve().parents[1] / "app.py"
    spec = importlib.util.spec_from_file_location("mhr_runtime_entrypoint", entrypoint)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load MHR runtime app.py")
    runtime_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime_module)
    MHRInference = runtime_module.MHRInference
    runtime_metadata = runtime_module.runtime_metadata
    create_app = runtime_module.create_app
except ModuleNotFoundError as exc:
    if exc.name not in {"torch", "fastapi"}:
        raise
    torch = None
    MHRInference = None
    runtime_metadata = None
    create_app = None
    DeformRequest = None


class FakeMHR:
    def __init__(self):
        self.last_inputs = None
        parents = [-1] + [0] * 126
        self.character_torch = SimpleNamespace(
            skeleton=SimpleNamespace(
                joint_names=[f"joint_{i}" for i in range(127)],
                joint_parents=torch.tensor(parents, dtype=torch.int32),
            ),
            mesh=SimpleNamespace(
                rest_vertices=torch.zeros((3, 3)),
                faces=torch.tensor([[0, 1, 2]], dtype=torch.int64),
            ),
            parameter_transform=SimpleNamespace(
                parameter_names=[f"pose_{i}" for i in range(204)] + [f"shape_{i}" for i in range(117)],
                parameter_transform=torch.zeros((127 * 7, 321), dtype=torch.float32),
            ),
            parameter_limits=SimpleNamespace(
                minmax_parameter_index=torch.tensor([0, 1, 205], dtype=torch.int64),
                minmax_min=torch.tensor([-2.0, -0.5, -1.0], dtype=torch.float32),
                minmax_max=torch.tensor([2.0, 0.5, 1.0], dtype=torch.float32),
            ),
        )
        self.character_torch.parameter_transform.parameter_transform[0, 0] = 1.5
        self.character_torch.parameter_transform.parameter_transform[1, 0] = -0.25
        self.character_torch.parameter_transform.parameter_transform[3, 0] = 0.5
        self.character_torch.parameter_transform.parameter_transform[6, 0] = 0.75
        self.character_torch.parameter_transform.parameter_transform[7, 1] = -2.0

    def eval(self):
        return self

    def __call__(self, **kwargs):
        self.last_inputs = kwargs
        vertices = torch.tensor(
            [[[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [0.0, 100.0, 0.0]]],
            dtype=torch.float32,
        )
        skeleton = torch.zeros((1, 127, 8), dtype=torch.float32)
        skeleton[:, 0, 0] = kwargs["model_parameters"][0, 0] * 10.0
        vertices[0, 1, 0] += kwargs["model_parameters"][0, 0] * 5.0
        skeleton[:, :, 6] = 1.0  # XYZW identity quaternion.
        skeleton[:, :, 7] = 1.0  # Uniform multiplicative scale.
        skeleton[:, 1:, 0] = 10.0
        return vertices, skeleton


@unittest.skipIf(torch is None, "full runtime dependencies are installed in the Docker image build")
class MHRInferenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = MHRInference(FakeMHR(), max_vertex_count=10)
        self.request = DeformRequest(
            identity_coeffs=[0.0] * 45,
            model_parameters=[0.0] * 204,
            face_expr_coeffs=[0.0] * 72,
        )

    def test_matches_upstream_viewer_last_declared_asset_limit(self):
        model = FakeMHR()
        model.character_torch.parameter_limits.minmax_parameter_index = torch.tensor(
            [0, 0, 1, 205], dtype=torch.int64
        )
        model.character_torch.parameter_limits.minmax_min = torch.tensor(
            [-2.0, -3.0, -0.5, -1.0], dtype=torch.float32
        )
        model.character_torch.parameter_limits.minmax_max = torch.tensor(
            [2.0, 3.0, 0.5, 1.0], dtype=torch.float32
        )
        engine = MHRInference(model)
        self.assertEqual(engine.pose_parameter_bounds[0], (-3.0, 3.0))
        self.assertEqual(engine.pose_parameter_bounds[1], (-0.5, 0.5))

    def test_exposes_official_semantic_face_expression_metadata(self):
        metadata = runtime_metadata()
        self.assertEqual(metadata["model_family"], "MHR v1.2.2")
        self.assertEqual(metadata["identity_coefficient_count"], 45)
        self.assertEqual(metadata["identity_coefficient_range"], {"min": -3.0, "max": 3.0})
        self.assertEqual(metadata["model_parameter_count"], 204)
        self.assertEqual(metadata["face_expression_count"], 72)
        self.assertEqual(len(metadata["face_expression_names"]), 72)
        self.assertEqual(metadata["face_expression_names"][24], "jawDrop")
        self.assertEqual(metadata["face_expression_range"], {"min": -1.0, "max": 1.0})
        self.assertFalse(metadata["pose_metadata_available"])
        self.assertFalse(metadata["rig_skeleton_available"])
        self.assertEqual(metadata["rig_joint_count"], 0)
        self.assertEqual(metadata["rig_joints"], [])

    def test_exposes_asset_derived_rig_hierarchy_without_inventing_anatomy(self):
        metadata = runtime_metadata(self.engine)
        self.assertTrue(metadata["rig_skeleton_available"])
        self.assertEqual(metadata["rig_joint_count"], 127)
        self.assertEqual(len(metadata["rig_joints"]), 127)
        root = metadata["rig_joints"][0]
        self.assertEqual(root, {
            "index": 0,
            "name": "joint_0",
            "parent_index": -1,
            "parent_name": None,
            "child_indices": list(range(1, 127)),
            "child_count": 126,
            "is_leaf": False,
            "depth": 0,
            "subtree_joint_count": 127,
        })
        child = metadata["rig_joints"][1]
        self.assertEqual(child["index"], 1)
        self.assertEqual(child["name"], "joint_1")
        self.assertEqual(child["parent_index"], 0)
        self.assertEqual(child["parent_name"], "joint_0")
        self.assertEqual(child["child_indices"], [])
        self.assertEqual(child["child_count"], 0)
        self.assertTrue(child["is_leaf"])
        self.assertEqual(child["depth"], 1)
        self.assertEqual(child["subtree_joint_count"], 1)
        self.assertNotIn("anatomical_name", child)
        self.assertNotIn("anatomical_region", child)

    def test_reports_branch_depth_and_subtree_size_from_asset_parent_indices(self):
        model = FakeMHR()
        parents = [-1] + [0] * 126
        parents[2] = 1
        model.character_torch.skeleton.joint_parents = torch.tensor(parents, dtype=torch.int32)
        engine = MHRInference(model)
        joints = runtime_metadata(engine)["rig_joints"]
        self.assertEqual(joints[0]["subtree_joint_count"], 127)
        self.assertEqual(joints[0]["child_indices"][:2], [1, 3])
        self.assertEqual(joints[1]["depth"], 1)
        self.assertEqual(joints[1]["child_indices"], [2])
        self.assertEqual(joints[1]["subtree_joint_count"], 2)
        self.assertFalse(joints[1]["is_leaf"])
        self.assertEqual(joints[2]["depth"], 2)
        self.assertTrue(joints[2]["is_leaf"])
        self.assertEqual(joints[2]["subtree_joint_count"], 1)

    def test_exposes_asset_derived_pose_names_limits_and_joint_influences(self):
        metadata = runtime_metadata(self.engine)
        self.assertTrue(metadata["pose_metadata_available"])
        self.assertEqual(len(metadata["pose_parameters"]), 204)
        first = metadata["pose_parameters"][0]
        self.assertEqual(first["name"], "pose_0")
        self.assertEqual(first["min"], -2.0)
        self.assertEqual(first["max"], 2.0)
        self.assertEqual(first["joints"], ["joint_0"])
        self.assertEqual(first["joint_influences"], [{
            "joint": "joint_0",
            "channels": [
                {"channel": "translation_x", "coefficient": 1.5},
                {"channel": "translation_y", "coefficient": -0.25},
                {"channel": "rotation_euler_x", "coefficient": 0.5},
                {"channel": "log2_scale", "coefficient": 0.75},
            ],
        }])
        self.assertEqual(metadata["pose_parameters"][1]["joints"], ["joint_1"])
        self.assertEqual(metadata["pose_parameters"][1]["joint_influences"], [{
            "joint": "joint_1",
            "channels": [{"channel": "translation_x", "coefficient": -2.0}],
        }])
        self.assertEqual(metadata["pose_parameters"][2]["joints"], [])
        self.assertFalse(metadata["pose_parameters"][2]["bounded"])
        self.assertIsNone(metadata["pose_parameters"][2]["min"])
        self.assertIsNone(metadata["pose_parameters"][2]["max"])
        self.assertEqual(metadata["pose_parameters"][2]["limit_source"], "unbounded")

    def test_pose_sensitivity_compares_one_parameter_against_baseline(self):
        from schemas import PoseSensitivityRequest
        request = PoseSensitivityRequest(
            baseline=self.request,
            parameter_index=0,
            delta=0.5,
        )
        result = self.engine.pose_sensitivity(request)
        self.assertEqual(result["experiment"], "single_parameter_finite_difference")
        self.assertEqual(result["verification"], "model_response_only_not_anatomical_validation")
        self.assertEqual(result["parameter"]["name"], "pose_0")
        self.assertEqual(result["parameter"]["perturbed_value"], 0.5)
        self.assertEqual(result["response"]["changed_joint_count"], 1)
        self.assertEqual(result["response"]["joint_deltas"][0]["joint_name"], "joint_0")
        self.assertAlmostEqual(result["response"]["joint_deltas"][0]["translation_delta_m"][0], 0.05)
        self.assertAlmostEqual(result["response"]["joint_deltas"][0]["translation_delta_m_per_parameter_unit"][0], 0.1)
        self.assertAlmostEqual(result["response"]["joint_deltas"][0]["rotation_delta_degrees_per_parameter_unit"], 0.0)
        self.assertAlmostEqual(result["response"]["vertex_displacement_max_m"], 0.025)
        self.assertAlmostEqual(result["response"]["vertex_displacement_max_m_per_parameter_unit"], 0.05)

    def test_pose_sensitivity_rejects_unbounded_or_out_of_range_parameters(self):
        from schemas import PoseSensitivityRequest
        with self.assertRaisesRegex(ValueError, "asset-declared parameter range"):
            self.engine.pose_sensitivity(PoseSensitivityRequest(
                baseline=self.request, parameter_index=2, delta=0.1
            ))
        with self.assertRaisesRegex(ValueError, "asset-declared limits"):
            self.engine.pose_sensitivity(PoseSensitivityRequest(
                baseline=self.request, parameter_index=0, delta=0.5
            ).model_copy(update={"baseline": self.request.model_copy(update={
                "model_parameters": [2.0] + [0.0] * 203
            })}))

    def test_pose_sensitivity_rejects_other_bounded_baseline_values_outside_limits(self):
        from schemas import PoseSensitivityRequest
        invalid_pose = [0.0] * 204
        invalid_pose[1] = 0.6  # Fake asset limit for parameter 1 is [-0.5, 0.5].
        invalid_request = self.request.model_copy(update={"model_parameters": invalid_pose})
        with self.assertRaisesRegex(ValueError, "model_parameters\\[1\\].*asset-declared limits"):
            self.engine.pose_sensitivity(PoseSensitivityRequest(
                baseline=invalid_request, parameter_index=0, delta=0.1
            ))

    def test_pose_sensitivity_rejects_numerically_tiny_delta(self):
        from schemas import PoseSensitivityRequest
        with self.assertRaisesRegex(ValueError, "at least 1e-8"):
            PoseSensitivityRequest(baseline=self.request, parameter_index=0, delta=1e-12)

    def test_pose_sensitivity_rejects_zero_delta(self):
        from schemas import PoseSensitivityRequest
        with self.assertRaisesRegex(ValueError, "non-zero"):
            self.engine.pose_sensitivity(PoseSensitivityRequest(
                baseline=self.request, parameter_index=0, delta=0.1
            ).model_copy(update={"delta": 0.0}))

    def test_rejects_non_finite_parameter_transform_metadata(self):
        model = FakeMHR()
        model.character_torch.parameter_transform.parameter_transform[0, 0] = float("nan")
        engine = MHRInference(model)
        with self.assertRaisesRegex(RuntimeError, "finite coefficients"):
            runtime_metadata(engine)

    def test_deform_rejects_identity_and_expression_coefficients_outside_metadata_ranges(self):
        invalid_identity = [0.0] * 45
        invalid_identity[7] = 3.01
        with self.assertRaisesRegex(ValueError, "identity_coeffs\\[7\\]"):
            self.engine.deform(self.request.model_copy(update={"identity_coeffs": invalid_identity}))

        invalid_expression = [0.0] * 72
        invalid_expression[24] = -1.01
        with self.assertRaisesRegex(ValueError, "face_expr_coeffs\\[24\\]"):
            self.engine.deform(self.request.model_copy(update={"face_expr_coeffs": invalid_expression}))

        self.assertIsNone(self.engine.model.last_inputs)

    def test_deform_rejects_asset_bounded_pose_values_outside_limits(self):
        invalid_pose = [0.0] * 204
        invalid_pose[0] = 2.01
        with self.assertRaisesRegex(ValueError, "model_parameters\\[0\\].*asset-declared limits"):
            self.engine.deform(self.request.model_copy(update={"model_parameters": invalid_pose}))

        invalid_pose[0] = 0.0
        invalid_pose[1] = -0.51
        with self.assertRaisesRegex(ValueError, "model_parameters\\[1\\].*asset-declared limits"):
            self.engine.deform(self.request.model_copy(update={"model_parameters": invalid_pose}))

        self.assertIsNone(self.engine.model.last_inputs)

    def test_deform_rejects_pose_values_that_overflow_float32(self):
        invalid_pose = [0.0] * 204
        invalid_pose[2] = 1e300
        with self.assertRaisesRegex(ValueError, "finite float32"):
            self.engine.deform(self.request.model_copy(update={"model_parameters": invalid_pose}))
        self.assertIsNone(self.engine.model.last_inputs)

    def test_deform_accepts_documented_identity_expression_and_pose_boundaries(self):
        identity = [0.0] * 45
        identity[0] = 3.0
        expression = [0.0] * 72
        expression[0] = -1.0
        pose = [0.0] * 204
        pose[0] = 2.0
        pose[1] = -0.5
        request = DeformRequest(
            identity_coeffs=identity,
            model_parameters=pose,
            face_expr_coeffs=expression,
        )
        self.engine.deform(request)
        self.assertIsNotNone(self.engine.model.last_inputs)

    def test_pose_sensitivity_rejects_invalid_identity_and_expression_baselines(self):
        from schemas import PoseSensitivityRequest
        invalid_identity = [0.0] * 45
        invalid_identity[0] = 3.1
        baseline = self.request.model_copy(update={"identity_coeffs": invalid_identity})
        with self.assertRaisesRegex(ValueError, "identity_coeffs"):
            self.engine.pose_sensitivity(PoseSensitivityRequest(
                baseline=baseline, parameter_index=0, delta=0.1
            ))

        invalid_expression = [0.0] * 72
        invalid_expression[0] = 1.1
        baseline = self.request.model_copy(update={"face_expr_coeffs": invalid_expression})
        with self.assertRaisesRegex(ValueError, "face_expr_coeffs"):
            self.engine.pose_sensitivity(PoseSensitivityRequest(
                baseline=baseline, parameter_index=0, delta=0.1
            ))

    def test_forwards_all_parameter_families_and_enables_pose_correctives(self):
        identity = [0.0] * 45
        pose = [0.0] * 204
        expression = [0.0] * 72
        identity[3] = 0.25
        pose[17] = -0.4
        expression[24] = 0.7
        request = DeformRequest(
            identity_coeffs=identity,
            model_parameters=pose,
            face_expr_coeffs=expression,
        )

        self.engine.deform(request)

        forwarded = self.engine.model.last_inputs
        self.assertIsNotNone(forwarded)
        torch.testing.assert_close(forwarded["identity_coeffs"], torch.tensor([identity], dtype=torch.float32))
        torch.testing.assert_close(forwarded["model_parameters"], torch.tensor([pose], dtype=torch.float32))
        torch.testing.assert_close(forwarded["face_expr_coeffs"], torch.tensor([expression], dtype=torch.float32))
        self.assertIs(forwarded["apply_correctives"], True)

    def test_returns_frontend_contract_and_meter_vertices(self):
        result = self.engine.deform(self.request)
        self.assertEqual(result["coordinate_units"], "meters")
        self.assertEqual(result["components_per_vertex"], 3)
        self.assertEqual(result["encoding"], "base64-float32-little-endian")
        self.assertEqual(result["vertex_count"], 3)
        vertices = np.frombuffer(base64.b64decode(result["vertices"]), dtype="<f4")
        np.testing.assert_allclose(
            vertices.reshape(3, 3),
            [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        )

    def test_returns_exact_native_triangle_topology(self):
        result = self.engine.topology()
        self.assertEqual(result["vertex_count"], 3)
        self.assertEqual(result["triangle_count"], 1)
        self.assertEqual(result["index_count"], 3)
        self.assertEqual(result["encoding"], "base64-uint32-little-endian")
        indices = np.frombuffer(base64.b64decode(result["indices"]), dtype="<u4")
        np.testing.assert_array_equal(indices, [0, 1, 2])

    def test_rejects_invalid_triangle_topology(self):
        model = FakeMHR()
        model.character_torch.mesh.faces = torch.tensor([[0, 1, 3]], dtype=torch.int64)
        with self.assertRaisesRegex(RuntimeError, "invalid vertex"):
            MHRInference(model)

    def test_returns_127_global_joints_with_parent_metadata(self):
        result = self.engine.deform(self.request)
        skeleton = result["skeleton"]
        self.assertEqual(skeleton["space"], "global")
        self.assertEqual(skeleton["joint_count"], 127)
        self.assertEqual(len(skeleton["joints"]), 127)
        self.assertEqual(skeleton["joints"][0]["parent_index"], -1)
        self.assertEqual(skeleton["joints"][1]["parent_index"], 0)
        self.assertEqual(skeleton["joints"][1]["global_position_m"], [0.1, 0.0, 0.0])
        self.assertEqual(skeleton["joints"][0]["global_rotation_xyzw"], [0.0, 0.0, 0.0, 1.0])

    def test_rejects_model_with_duplicate_joint_names(self):
        model = FakeMHR()
        model.character_torch.skeleton.joint_names[1] = "joint_0"
        with self.assertRaisesRegex(RuntimeError, "unique"):
            MHRInference(model)

    def test_rejects_model_over_vertex_limit(self):
        with self.assertRaisesRegex(RuntimeError, "vertex count"):
            MHRInference(FakeMHR(), max_vertex_count=2)

    def test_pose_sensitivity_route_runs_engine_and_returns_model_response(self):
        import asyncio
        from fastapi import HTTPException
        from schemas import PoseSensitivityRequest

        application = create_app(model_loader=lambda _path, _limit: self.engine)
        route = next(route for route in application.routes
                     if getattr(route, "path", None) == "/api/v1/pose-sensitivity")

        async def invoke():
            async with application.router.lifespan_context(application):
                return route.endpoint(PoseSensitivityRequest(
                    baseline=self.request, parameter_index=0, delta=0.5
                ))

        result = asyncio.run(invoke())
        self.assertEqual(result["verification"], "model_response_only_not_anatomical_validation")
        self.assertEqual(result["parameter"]["index"], 0)
        self.assertEqual(result["response"]["changed_joint_count"], 1)

        async def invoke_unbounded():
            async with application.router.lifespan_context(application):
                return route.endpoint(PoseSensitivityRequest(
                    baseline=self.request, parameter_index=2, delta=0.1
                ))

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(invoke_unbounded())
        self.assertEqual(raised.exception.status_code, 422)

    def test_pose_sensitivity_route_requires_ready_runtime(self):
        import asyncio
        from fastapi import HTTPException
        from schemas import PoseSensitivityRequest

        def unavailable_loader(_path, _limit):
            raise RuntimeError("synthetic model unavailable")

        application = create_app(model_loader=unavailable_loader)
        route = next(route for route in application.routes
                     if getattr(route, "path", None) == "/api/v1/pose-sensitivity")

        async def invoke():
            async with application.router.lifespan_context(application):
                return route.endpoint(PoseSensitivityRequest(
                    baseline=self.request, parameter_index=0, delta=0.1
                ))

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(invoke())
        self.assertEqual(raised.exception.status_code, 503)

    def test_rejects_cyclic_joint_hierarchy(self):
        model = FakeMHR()
        parents = [-1] + [0] * 126
        parents[1] = 2
        parents[2] = 1
        model.character_torch.skeleton.joint_parents = torch.tensor(parents, dtype=torch.int32)
        with self.assertRaisesRegex(RuntimeError, "cycle"):
            MHRInference(model)


if __name__ == "__main__":
    unittest.main()
