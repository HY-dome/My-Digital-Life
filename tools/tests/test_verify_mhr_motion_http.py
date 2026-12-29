"""Unit tests for MHR motion HTTP sampling-quality analysis."""
import importlib.util
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "verify_mhr_motion_http.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("verify_mhr_motion_http_sampling_tests", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load MHR motion HTTP acceptance helper")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MHRMotionSamplingQualityTests(unittest.TestCase):
    def test_reports_uniform_sampling_without_density_pass_fail_threshold(self):
        report = MODULE.analyze_motion_sampling_quality([0, 20, 40, 60])
        self.assertTrue(report["uniform_intervals"])
        self.assertEqual(report["sample_count"], 4)
        self.assertEqual(report["interval_count"], 3)
        self.assertEqual(report["interval_ms"]["minimum"], 20.0)
        self.assertEqual(report["interval_ms"]["median"], 20.0)
        self.assertEqual(report["interval_ms"]["maximum"], 20.0)
        self.assertAlmostEqual(report["sampling_rate_mean_hz"], 50.0)
        self.assertEqual(report["potential_undersampling_gap_indices"], [])
        self.assertEqual(report["density_interpretation"],
                         "descriptive_only_no_universal_sampling_density_threshold")

    def test_locates_non_uniform_and_potential_undersampling_intervals(self):
        report = MODULE.analyze_motion_sampling_quality([0, 100, 200, 700])
        self.assertFalse(report["uniform_intervals"])
        self.assertEqual(report["interval_ms"]["minimum"], 100.0)
        self.assertEqual(report["interval_ms"]["median"], 100.0)
        self.assertEqual(report["interval_ms"]["maximum"], 500.0)
        self.assertEqual(report["potential_undersampling_gap_indices"], [2])
        self.assertEqual(report["largest_gap"], {
            "interval_index": 2,
            "from_frame": 2,
            "to_frame": 3,
            "start_time_ms": 200.0,
            "end_time_ms": 700.0,
            "duration_ms": 500.0,
        })
        self.assertAlmostEqual(report["interval_ms"]["maximum_to_median_ratio"], 5.0)
        self.assertTrue(any("non-uniform" in warning for warning in report["warnings"]))
        self.assertTrue(any("descriptive heuristic" in warning for warning in report["warnings"]))

    def test_reports_single_interval_as_insufficient_for_variability_assessment(self):
        report = MODULE.analyze_motion_sampling_quality([10, 30])
        self.assertTrue(report["uniform_intervals"])
        self.assertTrue(any("Only one interval" in warning for warning in report["warnings"]))
        self.assertEqual(report["interval_ms"]["coefficient_of_variation"], 0.0)

    def test_rejects_non_increasing_or_non_finite_timestamps(self):
        for timestamps in ([0, 0], [10, 5], [0, float("nan")], [0, float("inf")]):
            with self.subTest(timestamps=timestamps), self.assertRaises(ValueError):
                MODULE.analyze_motion_sampling_quality(timestamps)

    def test_rejects_too_few_timestamps(self):
        with self.assertRaisesRegex(ValueError, "at least two"):
            MODULE.analyze_motion_sampling_quality([100])


if __name__ == "__main__":
    unittest.main()
