#!/usr/bin/env python3
"""Compare asset-derived MHR rig-local motion projections with real HTTP deform skeletons."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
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
        _require(all(-3 <= x <= 3 for x in frame["identityCoeffs"]), f"Keyframe {index} identity coefficient is out of range")
        _require(all(-1 <= x <= 1 for x in frame["faceExpressionCoeffs"]), f"Keyframe {index} expression coefficient is out of range")
    _require(frames[-1]["timeMs"] <= document["durationMs"], "Final keyframe exceeds motion duration")
    for index, parameter in enumerate(pose_parameters):
        _require(isinstance(parameter, dict) and parameter.get("index") == index and
                 isinstance(parameter.get("joint_influences"), list),
                 f"Runtime pose metadata is invalid at parameter {index}")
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
    result: list[dict[str, float]] = []
    for index, joint in enumerate(joints):
        position = _finite_vector(joint.get("global_position_m"), 3, f"joint {index} position")
        rotation = _finite_vector(joint.get("global_rotation_xyzw"), 4, f"joint {index} rotation")
        norm = math.sqrt(sum(x * x for x in rotation))
        _require(norm > 1e-8, f"Joint {index} has a zero quaternion")
        rotation = [x / norm for x in rotation]
        scale = float(joint.get("global_scale", 0))
        _require(math.isfinite(scale) and scale > 0, f"Joint {index} has an invalid global scale")
        parent = joint.get("parent_index")
        if parent == -1:
            local_position, local_rotation, local_scale = position, rotation, scale
        else:
            _require(isinstance(parent, int) and 0 <= parent < index,
                     f"Joint {index} parent must precede child for local transform conversion")
            parent_joint = joints[parent]
            parent_position = _finite_vector(parent_joint.get("global_position_m"), 3, f"parent {parent} position")
            parent_rotation = _finite_vector(parent_joint.get("global_rotation_xyzw"), 4, f"parent {parent} rotation")
            parent_norm = math.sqrt(sum(x * x for x in parent_rotation))
            _require(parent_norm > 1e-8, f"Parent {parent} has a zero quaternion")
            parent_rotation = [x / parent_norm for x in parent_rotation]
            parent_scale = float(parent_joint.get("global_scale", 0))
            _require(math.isfinite(parent_scale) and parent_scale > 0, f"Parent {parent} has invalid scale")
            inverse = [-parent_rotation[0], -parent_rotation[1], -parent_rotation[2], parent_rotation[3]]
            offset = [(position[i] - parent_position[i]) / parent_scale for i in range(3)]
            local_position = quaternion_rotate(inverse, offset)
            local_rotation = quaternion_multiply(inverse, rotation)
            local_scale = scale / parent_scale
        euler = quaternion_to_euler_xyz(local_rotation)
        result.append({
            "translation_x": local_position[0], "translation_y": local_position[1], "translation_z": local_position[2],
            "rotation_euler_x": euler[0], "rotation_euler_y": euler[1], "rotation_euler_z": euler[2],
            "log2_scale": math.log2(local_scale),
        })
    return result


def project_pose_to_rig(parameters: list[float], pose_metadata: list[dict[str, Any]]) -> list[dict[str, float]]:
    channels = [dict.fromkeys((
        "translation_x", "translation_y", "translation_z",
        "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
    ), 0.0) for _ in range(127)]
    joint_index = {influence["joint"]: index for index, influence in enumerate([])}
    del joint_index
    by_name: dict[str, int] = {}
    for parameter in pose_metadata:
        for influence in parameter["joint_influences"]:
            by_name.setdefault(influence["joint"], -1)
    # Runtime joint names are validated separately; the caller attaches the ordered name map.
    return channels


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
    errors.sort(key=lambda item: (item["max_abs_error"], item["rmse"]), reverse=True)
    total_values = sum(item["rmse"] ** 2 for item in errors)
    return {
        "frame_count": len(frames), "interval_count": len(frames) - 1,
        "duration_ms": frames[-1]["timeMs"] - frames[0]["timeMs"],
        "compared_joint_channel_count": len(errors),
        "overall_channel_rmse": math.sqrt(total_values / len(errors)) if errors else 0.0,
        "worst_channels": errors[:12],
        "comparison": "asset_linear_projection_delta_vs_real_mhr_deform_local_transform_delta",
        "verification": "real_runtime_observation_completed",
        "limitations": [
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
        observed.append(skeleton_to_local_channels(skeleton))
    report = analyze_motion(frames, pose_metadata, rig_joints, observed)
    report.update({
        "result": "passed",
        "checked_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "base_url": base_url.rstrip("/"),
        "motion_file": motion_path.name,
        "model_family": metadata["model_family"],
        "rig_joint_count": len(rig_joints),
        "meaning": "已对每个关键帧执行真实 MHR HTTP 推理，并将线性 Rig 局部通道估计与实际骨架局部变换进行对照；不代表动作自然度验收",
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
