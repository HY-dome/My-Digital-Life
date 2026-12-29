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



def _fixture_rig_and_skeletons(positions_by_frame):
    rig = [
        {"index": index, "name": f"joint_{index}", "parent_index": -1 if index == 0 else 0}
        for index in range(127)
    ]
    skeletons = []
    for frame_positions in positions_by_frame:
        joints = []
        for index in range(127):
            joints.append({
                "index": index, "name": f"joint_{index}",
                "parent_index": -1 if index == 0 else 0,
                "global_position_m": frame_positions.get(index, [0.0, 0.0, 0.0]),
                "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            })
        skeletons.append({"joints": joints})
    return rig, skeletons


class MHRMotionContinuityQualityTests(unittest.TestCase):
    def test_reports_peak_joint_and_actual_peak_times_for_derivatives(self):
        rig, skeletons = _fixture_rig_and_skeletons([
            {1: [0.0, 0.0, 0.0]}, {1: [1.0, 0.0, 0.0]},
            {1: [3.0, 0.0, 0.0]}, {1: [6.0, 0.0, 0.0]},
        ])
        report = MODULE.analyze_global_skeleton_continuity(skeletons, [0, 1000, 2000, 3000], rig)
        joint = report["per_joint"][1]["global_translation"]
        self.assertEqual(joint["velocity_m_per_s"]["max"], 3.0)
        self.assertEqual(joint["velocity_m_per_s"]["peak_sample_index"], 2)
        self.assertEqual(joint["velocity_m_per_s"]["peak_time_s"], 2.5)
        self.assertEqual(joint["acceleration_m_per_s2"]["max"], 1.0)
        self.assertEqual(joint["acceleration_m_per_s2"]["peak_time_s"], 1.0)
        self.assertEqual(joint["jerk_m_per_s3"]["max"], 0.0)
        self.assertEqual(report["peak_joint_summary"]["linear_velocity_m_per_s"]["joint_name"], "joint_1")
        self.assertEqual(report["peak_joint_summary"]["linear_velocity_m_per_s"]["peak_time_s"], 2.5)
        self.assertTrue(report["derivative_availability"]["jerk"])

    def test_marks_unavailable_derivatives_as_null_instead_of_zero(self):
        rig, skeletons = _fixture_rig_and_skeletons([
            {1: [0.0, 0.0, 0.0]}, {1: [1.0, 0.0, 0.0]},
        ])
        report = MODULE.analyze_global_skeleton_continuity(skeletons, [0, 1000], rig)
        metrics = report["per_joint"][1]["global_translation"]
        self.assertEqual(metrics["velocity_m_per_s"]["max"], 1.0)
        self.assertFalse(metrics["acceleration_m_per_s2"]["available"])
        self.assertIsNone(metrics["acceleration_m_per_s2"]["max"])
        self.assertFalse(metrics["jerk_m_per_s3"]["available"])
        self.assertFalse(report["derivative_availability"]["acceleration"])
        self.assertTrue(any("At least 3 frames" in warning for warning in report["warnings"]))

    def test_rejects_parent_topology_drift_between_rig_and_observed_skeleton(self):
        rig, skeletons = _fixture_rig_and_skeletons([
            {1: [0.0, 0.0, 0.0]}, {1: [1.0, 0.0, 0.0]},
        ])
        skeletons[1]["joints"][1]["parent_index"] = 2
        with self.assertRaisesRegex(ValueError, "parent-child topology"):
            MODULE.analyze_global_skeleton_continuity(skeletons, [0, 1000], rig)
        skeletons[1]["joints"][1]["parent_index"] = False
        with self.assertRaisesRegex(ValueError, "parent-child topology"):
            MODULE.analyze_global_skeleton_continuity(skeletons, [0, 1000], rig)

    def test_rejects_boolean_timestamps(self):
        rig, skeletons = _fixture_rig_and_skeletons([
            {1: [0.0, 0.0, 0.0]}, {1: [1.0, 0.0, 0.0]},
        ])
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            MODULE.analyze_global_skeleton_continuity(skeletons, [0, True], rig)

    def test_rejects_non_finite_derivative_overflow(self):
        rig, skeletons = _fixture_rig_and_skeletons([
            {1: [0.0, 0.0, 0.0]}, {1: [1.0e38, 0.0, 0.0]},
        ])
        with self.assertRaisesRegex(ValueError, "derivative overflowed"):
            MODULE.analyze_global_skeleton_continuity(skeletons, [0, 1.0e-300], rig)
