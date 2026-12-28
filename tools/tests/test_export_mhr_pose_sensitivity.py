"""MHR 204 维姿态参数敏感性导出工具测试。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.export_mhr_pose_sensitivity import (
    build_neutral_baseline,
    choose_delta,
    run_sweep,
    write_reports,
)


def metadata():
    parameters = []
    for index in range(204):
        bounded = index < 3
        parameters.append({
            "index": index,
            "name": f"pose_{index}",
            "bounded": bounded,
            "min": -1.0 if bounded else None,
            "max": 1.0 if bounded else None,
        })
    parameters[0]["min"] = 0.2
    parameters[0]["max"] = 0.8
    parameters[1]["min"] = -0.8
    parameters[1]["max"] = -0.2
    parameters[2]["min"] = 0.0
    parameters[2]["max"] = 0.0
    return {
        "model_family": "MHR v1.2.2",
        "pose_metadata_available": True,
        "pose_parameters": parameters,
    }


class PoseSensitivityExportTests(unittest.TestCase):
    def test_builds_neutral_baseline_clamped_to_asset_limits(self):
        baseline = build_neutral_baseline(metadata())
        self.assertEqual(len(baseline["identity_coeffs"]), 45)
        self.assertEqual(len(baseline["model_parameters"]), 204)
        self.assertEqual(len(baseline["face_expr_coeffs"]), 72)
        self.assertEqual(baseline["model_parameters"][:4], [0.2, -0.2, 0.0, 0.0])

    def test_delta_uses_larger_safe_direction_and_never_exceeds_maximum(self):
        meta = metadata()["pose_parameters"]
        self.assertAlmostEqual(choose_delta(meta[0], 0.2, 0.05), 0.05)
        self.assertAlmostEqual(choose_delta(meta[1], -0.2, 0.05), -0.05)
        self.assertIsNone(choose_delta(meta[2], 0.0, 0.05))
        self.assertIsNone(choose_delta(meta[3], 0.0, 0.05))

    @patch("tools.export_mhr_pose_sensitivity.request_json")
    def test_sweep_records_passed_skipped_and_failed_parameters(self, request):
        def fake_request(_url, payload, _timeout):
            if payload["parameter_index"] == 1:
                raise RuntimeError("HTTP 422: synthetic failure")
            return {
                "model_family": "MHR v1.2.2",
                "experiment": "single_parameter_finite_difference",
                "verification": "model_response_only_not_anatomical_validation",
                "parameter": {
                    "index": 0, "name": "pose_0", "baseline_value": 0.2,
                    "perturbed_value": 0.25, "delta": 0.05,
                    "asset_min": 0.2, "asset_max": 0.8,
                    "affected_joint_metadata": ["joint_0"],
                },
                "response": {
                    "changed_joint_count": 1,
                    "joint_deltas": [{
                        "joint_index": 0, "joint_name": "joint_0",
                        "translation_delta_m": [0.01, 0.0, 0.0],
                        "translation_delta_m_per_parameter_unit": [0.2, 0.0, 0.0],
                        "rotation_delta_degrees": 2.0,
                        "rotation_delta_degrees_per_parameter_unit": 40.0,
                        "scale_delta": 0.01,
                        "scale_delta_per_parameter_unit": 0.2,
                    }],
                    "vertex_count": 100,
                    "vertex_displacement_rms_m": 0.01,
                    "vertex_displacement_max_m": 0.02,
                    "vertex_displacement_rms_m_per_parameter_unit": 0.2,
                    "vertex_displacement_max_m_per_parameter_unit": 0.4,
                },
                "limitations": ["不是生物力学测量"],
            }
        request.side_effect = fake_request
        report = run_sweep("http://runtime", metadata(), maximum_delta=0.05)
        self.assertEqual(report["summary"], {
            "parameter_count": 204, "passed": 1, "skipped": 202, "failed": 1,
        })
        self.assertEqual(report["results"][0]["status"], "passed")
        self.assertEqual(report["results"][1]["status"], "failed")
        self.assertEqual(report["results"][3]["status"], "skipped")
        self.assertEqual(request.call_count, 2)

    def test_rejects_incomplete_or_duplicate_runtime_parameter_metadata(self):
        invalid = metadata()
        invalid["pose_metadata_available"] = False
        with self.assertRaisesRegex(RuntimeError, "姿态元数据"):
            run_sweep("http://runtime", invalid)

        duplicate = metadata()
        duplicate["pose_parameters"][1]["name"] = duplicate["pose_parameters"][0]["name"]
        with self.assertRaisesRegex(RuntimeError, "重复"):
            run_sweep("http://runtime", duplicate)

    @patch("tools.export_mhr_pose_sensitivity.request_json")
    def test_rejects_response_with_wrong_name_delta_or_joint_index(self, request):
        def fake_request(_url, _payload, _timeout):
            return {
                "model_family": "MHR v1.2.2",
                "experiment": "single_parameter_finite_difference",
                "verification": "model_response_only_not_anatomical_validation",
                "parameter": {
                    "index": 0, "name": "wrong_name", "baseline_value": 0.2,
                    "perturbed_value": 0.25, "delta": 0.05,
                    "asset_min": 0.2, "asset_max": 0.8,
                },
                "response": {},
                "limitations": [],
            }
        request.side_effect = fake_request
        report = run_sweep("http://runtime", metadata(), parameter_indices=[0])
        self.assertEqual(report["summary"]["failed"], 1)
        self.assertIn("索引或名称", report["results"][0]["error"])

    @patch("tools.export_mhr_pose_sensitivity.request_json")
    def test_supports_targeted_parameter_scan_and_records_metadata_digest(self, request):
        request.side_effect = lambda *_args: {
            "model_family": "MHR v1.2.2",
            "experiment": "single_parameter_finite_difference",
            "verification": "model_response_only_not_anatomical_validation",
            "parameter": {
                "index": 1, "name": "pose_1", "baseline_value": -0.2,
                "perturbed_value": -0.25, "delta": -0.05,
                "asset_min": -0.8, "asset_max": -0.2,
            },
            "response": {
                "changed_joint_count": 0, "joint_deltas": [],
                "vertex_count": 100,
                "vertex_displacement_rms_m": 0.0,
                "vertex_displacement_max_m": 0.0,
                "vertex_displacement_rms_m_per_parameter_unit": 0.0,
                "vertex_displacement_max_m_per_parameter_unit": 0.0,
            },
            "limitations": [],
        }
        report = run_sweep("http://runtime", metadata(), parameter_indices=[1, 1, 3], limit=1)
        self.assertEqual(report["summary"]["parameter_count"], 1)
        self.assertEqual(report["results"][0]["parameter_index"], 1)
        self.assertEqual(len(report["asset_metadata_sha256"]), 64)
        self.assertEqual(request.call_count, 1)

    def test_writes_machine_readable_json_and_utf8_csv(self):
        report = {
            "summary": {"parameter_count": 1, "passed": 1, "skipped": 0, "failed": 0},
            "results": [{
                "parameter_index": 0, "parameter_name": "pose_0", "status": "passed",
                "baseline_value": 0.0, "delta": 0.05,
                "response": {
                    "parameter": {"affected_joint_metadata": ["joint_0"]},
                    "response": {
                        "changed_joint_count": 1,
                        "joint_deltas": [{
                            "joint_name": "joint_0",
                            "translation_delta_m": [0.01, 0.0, 0.0],
                            "rotation_delta_degrees": 2.0,
                            "scale_delta": 0.01,
                        }],
                        "vertex_count": 100,
                        "vertex_displacement_rms_m": 0.01,
                        "vertex_displacement_max_m": 0.02,
                    },
                },
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            json_path, csv_path = write_reports(report, Path(directory))
            self.assertTrue(json_path.exists())
            self.assertTrue(csv_path.exists())
            self.assertIn("pose_0", json_path.read_text(encoding="utf-8"))
            csv_text = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("joint_0", csv_text)
            self.assertIn("max_rotation_delta_degrees", csv_text)
            self.assertIn("2.0", csv_text)
            self.assertIn("vertex_count", csv_text)


if __name__ == "__main__":
    unittest.main()
