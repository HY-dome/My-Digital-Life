#!/usr/bin/env python3
"""Compare asset-derived MHR rig-local motion projections with real HTTP deform skeletons."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any

from verify_mhr_runtime_http import _request_json, validate_deform, validate_health


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _finite_vector(value: Any, length: int, label: str) -> list[float]:
    _require(isinstance(value, list) and len(value) == length, f"{label} must contain {length} values")
    _require(all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in value),
             f"{label} must contain finite numbers")
    return [float(x) for x in value]


def validate_motion_document(document: Any, metadata: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    _require(isinstance(document, dict) and document.get("schema") == "mhr-motion-clip/v1",
             "Unsupported MHR motion document schema")
    model = document.get("model")
    _require(isinstance(model, dict), "Motion document has no model metadata")
    _require(model.get("family") == metadata.get("model_family"), "Motion document belongs to a different MHR model family")
    _require(model.get("identityCoefficientCount") == 45 and model.get("poseParameterCount") == 204 and
             model.get("faceExpressionCount") == 72, "Motion document coefficient dimensions are incompatible")
    pose_parameters = metadata.get("pose_parameters")
    joints = metadata.get("rig_joints")
    _require(metadata.get("pose_metadata_available") is True and isinstance(pose_parameters, list) and len(pose_parameters) == 204,
             "Runtime does not expose complete asset-derived pose influence metadata")
    _require(metadata.get("rig_skeleton_available") is True and metadata.get("rig_joint_count") == 127 and
             isinstance(joints, list) and len(joints) == 127, "Runtime does not expose the 127-joint rig")
    _require(model.get("poseParameterNames") == [p.get("name") for p in pose_parameters],
             "Motion pose parameter names do not match the loaded MHR assets")
    _require(model.get("faceExpressionNames") == metadata.get("face_expression_names"),
             "Motion face expression names do not match the loaded MHR assets")
    _require(model.get("identityCoefficientRange") == metadata.get("identity_coefficient_range"),
             "Motion identity coefficient range does not match the runtime")
    _require(isinstance(document.get("durationMs"), (int, float)) and
             0 < document["durationMs"] <= 600000, "Motion duration is outside the supported range")
    frames = document.get("keyframes")
    _require(isinstance(frames, list) and 2 <= len(frames) <= 500, "Motion must contain 2 to 500 keyframes")
    identity_range = metadata.get("identity_coefficient_range")
    expression_range = metadata.get("face_expression_range")
    _require(isinstance(identity_range, dict) and isinstance(expression_range, dict),
             "Runtime coefficient ranges are unavailable")
    identity_min, identity_max = identity_range.get("min"), identity_range.get("max")
    expression_min, expression_max = expression_range.get("min"), expression_range.get("max")
    _require(all(isinstance(value, (int, float)) and math.isfinite(value)
                 for value in (identity_min, identity_max, expression_min, expression_max)) and
             identity_min <= identity_max and expression_min <= expression_max,
             "Runtime coefficient ranges are invalid")
    previous = -1.0
    for index, frame in enumerate(frames):
        _require(isinstance(frame, dict), f"Keyframe {index} must be an object")
        time_ms = frame.get("timeMs")
        _require(isinstance(time_ms, (int, float)) and math.isfinite(time_ms) and time_ms > previous and
                 time_ms <= document["durationMs"], f"Keyframe {index} timestamp is invalid")
        _require(index != 0 or time_ms == 0, "Motion must start at time 0")
        previous = float(time_ms)
        frame["identityCoeffs"] = _finite_vector(frame.get("identityCoeffs"), 45, f"keyframe {index} identityCoeffs")
        frame["modelParameters"] = _finite_vector(frame.get("modelParameters"), 204, f"keyframe {index} modelParameters")
        frame["faceExpressionCoeffs"] = _finite_vector(frame.get("faceExpressionCoeffs"), 72, f"keyframe {index} faceExpressionCoeffs")
        _require(all(identity_min <= x <= identity_max for x in frame["identityCoeffs"]),
                 f"Keyframe {index} identity coefficient is out of range")
        _require(all(expression_min <= x <= expression_max for x in frame["faceExpressionCoeffs"]),
                 f"Keyframe {index} expression coefficient is out of range")
    _require(frames[-1]["timeMs"] <= document["durationMs"], "Final keyframe exceeds motion duration")
    for index, parameter in enumerate(pose_parameters):
        _require(isinstance(parameter, dict) and parameter.get("index") == index and
                 isinstance(parameter.get("joint_influences"), list),
                 f"Runtime pose metadata is invalid at parameter {index}")
        parameter_min, parameter_max = parameter.get("min"), parameter.get("max")
        for frame_index, frame in enumerate(frames):
            value = frame["modelParameters"][index]
            _require(parameter_min is None or value >= parameter_min,
                     f"Keyframe {frame_index} pose parameter {index} is below its asset limit")
            _require(parameter_max is None or value <= parameter_max,
                     f"Keyframe {frame_index} pose parameter {index} is above its asset limit")
        for influence in parameter["joint_influences"]:
            _require(isinstance(influence, dict) and isinstance(influence.get("joint"), str) and
                     isinstance(influence.get("channels"), list), f"Invalid influence metadata at parameter {index}")
            for channel in influence["channels"]:
                _require(channel.get("channel") in (
                    "translation_x", "translation_y", "translation_z",
                    "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
                ) and isinstance(channel.get("coefficient"), (int, float)) and
                math.isfinite(channel["coefficient"]), f"Invalid rig channel influence at parameter {index}")
    _require(all(isinstance(j, dict) and j.get("index") == i and isinstance(j.get("name"), str)
                 for i, j in enumerate(joints)), "Runtime rig joint order is invalid")
    return frames, pose_parameters


def quaternion_multiply(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]


def quaternion_rotate(q: list[float], vector: list[float]) -> list[float]:
    pure = [vector[0], vector[1], vector[2], 0.0]
    inverse = [-q[0], -q[1], -q[2], q[3]]
    rotated = quaternion_multiply(quaternion_multiply(q, pure), inverse)
    return rotated[:3]


def quaternion_to_euler_xyz(q: list[float]) -> list[float]:
    x, y, z, w = q
    sin_x = 2 * (w * x + y * z)
    cos_x = 1 - 2 * (x * x + y * y)
    angle_x = math.atan2(sin_x, cos_x)
    sin_y = 2 * (w * y - z * x)
    angle_y = math.copysign(math.pi / 2, sin_y) if abs(sin_y) >= 1 else math.asin(sin_y)
    sin_z = 2 * (w * z + x * y)
    cos_z = 1 - 2 * (y * y + z * z)
    angle_z = math.atan2(sin_z, cos_z)
    return [angle_x, angle_y, angle_z]


def wrap_angle(value: float) -> float:
    return (value + math.pi) % (2 * math.pi) - math.pi


def skeleton_to_local_channels(skeleton: dict[str, Any]) -> list[dict[str, float]]:
    joints = skeleton["joints"]
    positions = [_finite_vector(joint.get("global_position_m"), 3, f"joint {index} position")
                 for index, joint in enumerate(joints)]
    rotations = []
    scales = []
    parents = []
    for index, joint in enumerate(joints):
        rotation = _finite_vector(joint.get("global_rotation_xyzw"), 4, f"joint {index} rotation")
        norm = math.sqrt(sum(x * x for x in rotation))
        _require(norm > 1e-8, f"Joint {index} has a zero quaternion")
        rotations.append([x / norm for x in rotation])
        scale = float(joint.get("global_scale", 0))
        _require(math.isfinite(scale) and scale > 0, f"Joint {index} has an invalid global scale")
        scales.append(scale)
        parent = joint.get("parent_index")
        _require(isinstance(parent, int) and not isinstance(parent, bool) and
                 (parent == -1 or 0 <= parent < len(joints) and parent != index),
                 f"Joint {index} has an invalid parent index")
        parents.append(parent)

    result: list[dict[str, float] | None] = [None] * len(joints)
    for index, parent in enumerate(parents):
        if parent == -1:
            local_position, local_rotation, local_scale = positions[index], rotations[index], scales[index]
        else:
            parent_rotation = rotations[parent]
            inverse = [-parent_rotation[0], -parent_rotation[1], -parent_rotation[2], parent_rotation[3]]
            offset = [(positions[index][axis] - positions[parent][axis]) / scales[parent] for axis in range(3)]
            local_position = quaternion_rotate(inverse, offset)
            local_rotation = quaternion_multiply(inverse, rotations[index])
            local_scale = scales[index] / scales[parent]
        euler = quaternion_to_euler_xyz(local_rotation)
        result[index] = {
            "translation_x": local_position[0], "translation_y": local_position[1], "translation_z": local_position[2],
            "rotation_euler_x": euler[0], "rotation_euler_y": euler[1], "rotation_euler_z": euler[2],
            "log2_scale": math.log2(local_scale),
        }
    return [joint for joint in result if joint is not None]


def _summarize_magnitudes(
    values: list[float], sample_times_s: list[float] | None = None
) -> dict[str, Any]:
    if not values:
        return {
            "available": False, "sample_count": 0, "rms": None, "max": None,
            "peak_sample_index": None, "peak_time_s": None,
        }
    _require(all(math.isfinite(value) and value >= 0 for value in values),
             "Motion derivative magnitudes must be finite and non-negative")
    if sample_times_s is not None:
        _require(len(sample_times_s) == len(values),
                 "Motion derivative timestamps do not match derivative samples")
    peak_index = max(range(len(values)), key=values.__getitem__)
    return {
        "available": True, "sample_count": len(values),
        "rms": math.hypot(*values) / math.sqrt(len(values)),
        "max": values[peak_index], "peak_sample_index": peak_index,
        "peak_time_s": sample_times_s[peak_index] if sample_times_s is not None else None,
    }


def _largest_joint_peak(per_joint: list[dict[str, Any]], group: str, metric: str) -> dict[str, Any]:
    candidates = [joint for joint in per_joint if joint[group][metric]["available"]]
    if not candidates:
        return {"available": False, "joint_index": None, "joint_name": None, "peak": None}
    joint = max(candidates, key=lambda item: item[group][metric]["max"])
    result = joint[group][metric]
    return {
        "available": True, "joint_index": joint["joint_index"], "joint_name": joint["joint_name"],
        "peak": result["max"], "peak_sample_index": result["peak_sample_index"],
        "peak_time_s": result["peak_time_s"],
    }


def _differentiate_vectors(samples: list[list[float]], times: list[float]) -> tuple[list[list[float]], list[float]]:
    _require(len(samples) == len(times), "Motion sample values and timestamps must have equal lengths")
    derivatives: list[list[float]] = []
    midpoints: list[float] = []
    for index in range(len(samples) - 1):
        duration = times[index + 1] - times[index]
        _require(duration > 0 and math.isfinite(duration), "Motion sample timestamps must be strictly increasing")
        derivative = [(b - a) / duration for a, b in zip(samples[index], samples[index + 1])]
        _require(all(math.isfinite(value) for value in derivative),
                 "Motion derivative overflowed or produced a non-finite value")
        derivatives.append(derivative)
        midpoint = (times[index] + times[index + 1]) / 2
        _require(math.isfinite(midpoint), "Motion derivative timestamp is not finite")
        midpoints.append(midpoint)
    return derivatives, midpoints


def _quaternion_angular_velocity_vector(a: list[float], b: list[float], duration_seconds: float) -> list[float]:
    dot = sum(x * y for x, y in zip(a, b))
    shortest_b = b if dot >= 0 else [-value for value in b]
    inverse_a = [-a[0], -a[1], -a[2], a[3]]
    delta = quaternion_multiply(shortest_b, inverse_a)
    norm = math.sqrt(sum(value * value for value in delta))
    _require(math.isfinite(norm) and norm > 1e-8, "Quaternion delta is degenerate")
    delta = [value / norm for value in delta]
    vector_norm = math.sqrt(sum(value * value for value in delta[:3]))
    if vector_norm < 1e-12:
        return [0.0, 0.0, 0.0]
    angle = 2.0 * math.atan2(vector_norm, max(-1.0, min(1.0, delta[3])))
    return [value / vector_norm * angle / duration_seconds for value in delta[:3]]


def _linear_percentile(values: list[float], percentile: float) -> float:
    _require(bool(values) and 0.0 <= percentile <= 100.0, "Percentile requires values and a range from 0 to 100")
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def analyze_motion_sampling_quality(timestamps_ms: list[float]) -> dict[str, Any]:
    _require(isinstance(timestamps_ms, list) and len(timestamps_ms) >= 2,
             "Motion sampling analysis requires at least two timestamps")
    _require(all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                 for value in timestamps_ms), "Motion sampling timestamps must be finite numbers")
    _require(all(timestamps_ms[index] < timestamps_ms[index + 1]
                 for index in range(len(timestamps_ms) - 1)),
             "Motion sampling timestamps must be strictly increasing")
    intervals = [float(timestamps_ms[index + 1] - timestamps_ms[index])
                 for index in range(len(timestamps_ms) - 1)]
    median_interval = float(__import__("statistics").median(intervals))
    mean_interval = sum(intervals) / len(intervals)
    interval_stddev = math.sqrt(sum((value - mean_interval) ** 2 for value in intervals) / len(intervals))
    uniform = all(math.isclose(value, median_interval, rel_tol=1e-9, abs_tol=1e-9)
                  for value in intervals)
    long_gap_indices = [index for index, value in enumerate(intervals)
                        if value > median_interval * 2.0]
    largest_index = max(range(len(intervals)), key=intervals.__getitem__)
    warnings = []
    if not uniform:
        warnings.append("Keyframe intervals are non-uniform; derivative estimates use actual timestamps.")
    if long_gap_indices:
        warnings.append("Intervals greater than 2x the median are potential undersampling gaps; this is a descriptive heuristic, not a pass/fail threshold.")
    if len(intervals) == 1:
        warnings.append("Only one interval is available; sampling variability cannot be assessed.")
    return {
        "sample_count": len(timestamps_ms),
        "interval_count": len(intervals),
        "duration_ms": float(timestamps_ms[-1] - timestamps_ms[0]),
        "sampling_rate_mean_hz": 1000.0 / mean_interval,
        "interval_ms": {
            "minimum": min(intervals),
            "median": median_interval,
            "mean": mean_interval,
            "p95": _linear_percentile(intervals, 95.0),
            "maximum": max(intervals),
            "coefficient_of_variation": interval_stddev / mean_interval,
            "maximum_to_median_ratio": max(intervals) / median_interval,
        },
        "uniform_intervals": uniform,
        "potential_undersampling_gap_indices": long_gap_indices,
        "largest_gap": {
            "interval_index": largest_index,
            "from_frame": largest_index,
            "to_frame": largest_index + 1,
            "start_time_ms": float(timestamps_ms[largest_index]),
            "end_time_ms": float(timestamps_ms[largest_index + 1]),
            "duration_ms": intervals[largest_index],
        },
        "density_interpretation": "descriptive_only_no_universal_sampling_density_threshold",
        "warnings": warnings,
        "limitations": [
            "The 2x-median gap flag is a transparent heuristic for review, not a validated motion-quality threshold.",
            "No universal sample-rate threshold is inferred; required density depends on the motion and intended use.",
            "Keyframe-only sampling can miss events between samples even when intervals are uniform.",
        ],
    }


def analyze_global_skeleton_continuity(
    skeletons: list[dict[str, Any]], timestamps_ms: list[float], rig_joints: list[dict[str, Any]]
) -> dict[str, Any]:
    _require(len(skeletons) == len(timestamps_ms) and len(skeletons) >= 2,
             "Global skeleton continuity requires one skeleton per motion keyframe")
    _require(all(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t)
                 for t in timestamps_ms) and
             all(timestamps_ms[i] < timestamps_ms[i + 1] for i in range(len(timestamps_ms) - 1)),
             "Global skeleton timestamps must be finite numbers in strictly increasing order")
    _require(len(rig_joints) == 127, "Global skeleton continuity requires the 127-joint rig")
    times = [value / 1000.0 for value in timestamps_ms]
    per_joint: list[dict[str, Any]] = []
    for joint_index, rig_joint in enumerate(rig_joints):
        positions: list[list[float]] = []
        rotations: list[list[float]] = []
        for frame_index, skeleton in enumerate(skeletons):
            joints = skeleton.get("joints") if isinstance(skeleton, dict) else None
            _require(isinstance(joints, list) and len(joints) == 127,
                     f"Frame {frame_index} does not contain 127 global joints")
            joint = joints[joint_index]
            _require(joint.get("index") == joint_index and joint.get("name") == rig_joint.get("name"),
                     f"Frame {frame_index} rig joint order differs at index {joint_index}")
            expected_parent = rig_joint.get("parent_index")
            _require(isinstance(expected_parent, int) and not isinstance(expected_parent, bool) and
                     (expected_parent == -1 or 0 <= expected_parent < 127 and expected_parent != joint_index),
                     f"Runtime rig parent index is invalid at joint {joint_index}")
            actual_parent = joint.get("parent_index")
            _require(isinstance(actual_parent, int) and not isinstance(actual_parent, bool) and
                     actual_parent == expected_parent,
                     f"Frame {frame_index} parent-child topology differs at joint {joint_index}")
            position = _finite_vector(joint.get("global_position_m"), 3,
                                       f"frame {frame_index} joint {joint_index} global position")
            rotation = _finite_vector(joint.get("global_rotation_xyzw"), 4,
                                       f"frame {frame_index} joint {joint_index} global rotation")
            norm = math.sqrt(sum(value * value for value in rotation))
            _require(abs(norm - 1.0) <= 1e-3, f"Frame {frame_index} joint {joint_index} quaternion is not normalized")
            positions.append(position)
            rotations.append([value / norm for value in rotation])

        linear_velocity, velocity_times = _differentiate_vectors(positions, times)
        linear_acceleration, acceleration_times = _differentiate_vectors(linear_velocity, velocity_times)
        linear_jerk, jerk_times = _differentiate_vectors(linear_acceleration, acceleration_times)
        angular_velocity_vectors = [
            _quaternion_angular_velocity_vector(
                rotations[index], rotations[index + 1], times[index + 1] - times[index]
            )
            for index in range(len(rotations) - 1)
        ]
        angular_acceleration, angular_acceleration_times = _differentiate_vectors(
            angular_velocity_vectors, velocity_times
        )
        angular_jerk, angular_jerk_times = _differentiate_vectors(angular_acceleration, angular_acceleration_times)
        equivalent_sign_flips = sum(
            sum(a * b for a, b in zip(rotations[index], rotations[index + 1])) < 0
            for index in range(len(rotations) - 1)
        )
        per_joint.append({
            "joint_index": joint_index,
            "joint_name": rig_joint["name"],
            "global_translation": {
                "velocity_m_per_s": _summarize_magnitudes([math.hypot(*vector) for vector in linear_velocity], velocity_times),
                "acceleration_m_per_s2": _summarize_magnitudes([math.hypot(*vector) for vector in linear_acceleration], acceleration_times),
                "jerk_m_per_s3": _summarize_magnitudes([math.hypot(*vector) for vector in linear_jerk], jerk_times),
            },
            "global_rotation": {
                "angular_velocity_rad_per_s": _summarize_magnitudes([math.hypot(*vector) for vector in angular_velocity_vectors], velocity_times),
                "angular_acceleration_rad_per_s2": _summarize_magnitudes([math.hypot(*vector) for vector in angular_acceleration], angular_acceleration_times),
                "angular_jerk_rad_per_s3": _summarize_magnitudes([math.hypot(*vector) for vector in angular_jerk], angular_jerk_times),
                "quaternion_sign_equivalent_transitions": equivalent_sign_flips,
            },
        })
    sampling_quality = analyze_motion_sampling_quality(timestamps_ms)
    warnings = list(sampling_quality["warnings"])
    if len(timestamps_ms) < 3:
        warnings.append("At least 3 frames are required to estimate acceleration; acceleration and jerk are unavailable.")
    elif len(timestamps_ms) < 4:
        warnings.append("At least 4 frames are required to estimate jerk; jerk is unavailable.")
    peak_summary = {
        "linear_velocity_m_per_s": _largest_joint_peak(per_joint, "global_translation", "velocity_m_per_s"),
        "linear_acceleration_m_per_s2": _largest_joint_peak(per_joint, "global_translation", "acceleration_m_per_s2"),
        "linear_jerk_m_per_s3": _largest_joint_peak(per_joint, "global_translation", "jerk_m_per_s3"),
        "angular_velocity_rad_per_s": _largest_joint_peak(per_joint, "global_rotation", "angular_velocity_rad_per_s"),
        "angular_acceleration_rad_per_s2": _largest_joint_peak(per_joint, "global_rotation", "angular_acceleration_rad_per_s2"),
        "angular_jerk_rad_per_s3": _largest_joint_peak(per_joint, "global_rotation", "angular_jerk_rad_per_s3"),
    }
    return {
        "measurement_space": "real_mhr_global_skeleton_trajectory",
        "timestamp_basis": "exported_keyframe_time_ms",
        "derivative_method": "finite_difference_between_actual_sample_times",
        "joint_count": len(per_joint),
        "sampling_quality": sampling_quality,
        "derivative_availability": {
            "velocity": len(timestamps_ms) >= 2, "acceleration": len(timestamps_ms) >= 3,
            "jerk": len(timestamps_ms) >= 4, "minimum_frames_for_jerk": 4,
        },
        "peak_joint_summary": peak_summary,
        "warnings": warnings,
        "per_joint": per_joint,
        "interpretation": "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation",
        "interpretation": "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation",
        "limitations": [
            "Velocities, accelerations and jerk are finite-difference estimates at sparse keyframes, not continuous-time motion.",
            "Angular rates use shortest quaternion geodesic distance and avoid Euler-angle wrap discontinuities.",
            "The metrics do not validate semantic action correctness, balance, ground contact, muscle forces, injury safety, or naturalness.",
            "Sparse or uneven keyframes can hide motion between samples; increase sampling density before interpreting peaks."
        ],
    }


def analyze_motion(frames: list[dict[str, Any]], pose_metadata: list[dict[str, Any]],
                   rig_joints: list[dict[str, Any]], observed: list[list[dict[str, float]]]) -> dict[str, Any]:
    joint_indices = {joint["name"]: joint["index"] for joint in rig_joints}
    projected_frames: list[list[dict[str, float]]] = []
    for frame in frames:
        projected = [dict.fromkeys((
            "translation_x", "translation_y", "translation_z",
            "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
        ), 0.0) for _ in range(127)]
        for parameter in pose_metadata:
            coefficient = frame["modelParameters"][parameter["index"]]
            if coefficient == 0:
                continue
            for influence in parameter["joint_influences"]:
                index = joint_indices[influence["joint"]]
                for channel in influence["channels"]:
                    projected[index][channel["channel"]] += coefficient * float(channel["coefficient"])
        projected_frames.append(projected)

    baseline_projection = projected_frames[0]
    baseline_observed = observed[0]
    errors: list[dict[str, Any]] = []
    for joint_index, joint in enumerate(rig_joints):
        for channel in (
            "translation_x", "translation_y", "translation_z",
            "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
        ):
            squared = 0.0
            maximum = 0.0
            count = 0
            predicted_max = 0.0
            observed_max = 0.0
            for frame_index in range(1, len(frames)):
                predicted = projected_frames[frame_index][joint_index][channel] - baseline_projection[joint_index][channel]
                actual = observed[frame_index][joint_index][channel] - baseline_observed[joint_index][channel]
                if channel.startswith("rotation_euler_"):
                    actual = wrap_angle(actual)
                    predicted = wrap_angle(predicted)
                difference = predicted - actual
                if channel.startswith("rotation_euler_"):
                    difference = wrap_angle(difference)
                squared += difference * difference
                maximum = max(maximum, abs(difference))
                predicted_max = max(predicted_max, abs(predicted))
                observed_max = max(observed_max, abs(actual))
                count += 1
            if predicted_max > 1e-9 or observed_max > 1e-9:
                errors.append({
                    "joint_index": joint_index, "joint_name": joint["name"], "channel": channel,
                    "rmse": math.sqrt(squared / count), "max_abs_error": maximum,
                    "predicted_max_abs_delta": predicted_max, "observed_max_abs_delta": observed_max,
                    "unit": "meters" if channel.startswith("translation_") else
                            "radians" if channel.startswith("rotation_euler_") else "log2-scale",
                })
    unit_metrics: dict[str, dict[str, Any]] = {}
    for unit in ("meters", "radians", "log2-scale"):
        unit_errors = [item for item in errors if item["unit"] == unit]
        if unit_errors:
            unit_errors.sort(key=lambda item: (item["max_abs_error"], item["rmse"]), reverse=True)
            unit_metrics[unit] = {
                "compared_joint_channel_count": len(unit_errors),
                "rmse": math.sqrt(sum(item["rmse"] ** 2 for item in unit_errors) / len(unit_errors)),
                "max_abs_error": max(item["max_abs_error"] for item in unit_errors),
                "worst_channels": unit_errors[:8],
            }
    return {
        "frame_count": len(frames), "interval_count": len(frames) - 1,
        "duration_ms": frames[-1]["timeMs"] - frames[0]["timeMs"],
        "compared_joint_channel_count": len(errors),
        "has_nonzero_motion_signal": bool(errors),
        "unit_metrics": unit_metrics,
        "comparison": "asset_linear_projection_delta_vs_real_mhr_deform_local_transform_delta",
        "verification": "real_runtime_observation_completed",
        "limitations": [
            "No aggregate RMSE is calculated across meters, radians, and log2-scale because those units are not directly comparable.",
            "This compares rig-local transform channels, not anatomical joint angles.",
            "Quaternion rotations are converted to XYZ Euler angles; Euler representation is non-unique and can be unstable near singularities.",
            "The linear projection is an asset-derived approximation; nonlinear correctives and global kinematic coupling are not modeled.",
            "The result does not validate semantic action correctness, balance, ground contact, muscle forces, injury safety, or naturalness."
        ],
    }


def run_motion_acceptance(base_url: str, motion_path: Path, timeout: float) -> dict[str, Any]:
    document = json.loads(motion_path.read_text(encoding="utf-8"))
    validate_health(_request_json(base_url, "/health", timeout))
    metadata = _request_json(base_url, "/api/v1/metadata", timeout)
    frames, pose_metadata = validate_motion_document(document, metadata)
    rig_joints = metadata["rig_joints"]
    observed = []
    observed_skeletons = []
    dimensions = {"joint_count": 127, "vertex_count": None, "triangle_count": None}
    for index, frame in enumerate(frames):
        body = {
            "identity_coeffs": frame["identityCoeffs"],
            "model_parameters": frame["modelParameters"],
            "face_expr_coeffs": frame["faceExpressionCoeffs"],
        }
        payload = _request_json(base_url, "/api/v1/deform", timeout, body)
        if dimensions["vertex_count"] is None:
            dimensions["vertex_count"] = payload.get("vertex_count")
        _, skeleton = validate_deform(payload, dimensions)
        observed_skeletons.append(skeleton)
        observed.append(skeleton_to_local_channels(skeleton))
    report = analyze_motion(frames, pose_metadata, rig_joints, observed)
    report["global_skeleton_continuity"] = analyze_global_skeleton_continuity(
        observed_skeletons, [frame["timeMs"] for frame in frames], rig_joints
    )
    report.update({
        "result": "comparison_completed",
        "checked_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "base_url": base_url.rstrip("/"),
        "motion_file": motion_path.name,
        "model_family": metadata["model_family"],
        "rig_joint_count": len(rig_joints),
        "meaning": "已对每个关键帧执行真实 MHR HTTP 推理并完成逐单位误差比较；不代表动作自然度验收",
    })
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="使用真实 MHR HTTP 推理验证动作关键帧的 Rig 局部变换估计")
    parser.add_argument("--base-url", default="http://127.0.0.1:8892")
    parser.add_argument("--motion-file", required=True, type=Path, help="从浏览器导出的 mhr-motion-clip/v1 JSON 文件")
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout 必须大于 0")
    try:
        report = run_motion_acceptance(args.base_url, args.motion_file, args.timeout)
    except (RuntimeError, ValueError, OSError, KeyError, TypeError) as exc:
        print(f"MHR 动作真实推理对照验收失败：{exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
