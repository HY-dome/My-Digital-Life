"""面向沙盒身体动作计划的确定性失败关闭安全门禁。

This gate is deliberately separate from language-model proposals. It evaluates
only persisted, typed state and never issues actuator commands.
"""
from __future__ import annotations

import math
from typing import Any


class BodyActionSafetyError(ValueError):
    """当身体动作计划未通过独立安全审查时抛出。"""


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, TypeError, ValueError):
        return False


def _valid_revision(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def evaluate_body_action_safety(
    plan: dict[str, Any], *,
    life_status: str,
    autonomy_enabled: bool,
    simulation_status: str,
    current_pose_revision: int,
    balance_frame: dict[str, Any] | None,
    muscle_force_limits_n: dict[str, float],
    muscle_parameter_provenance: dict[str, dict[str, Any]] | None = None,
    body_state_freshness: dict[str, Any] | None = None,
) -> dict[str, Any]:
    reasons: list[str] = []
    warnings: list[str] = []

    if not isinstance(plan, dict):
        reasons.append("invalid_action_plan")
        plan = {}
    if not isinstance(muscle_force_limits_n, dict):
        reasons.append("invalid_muscle_force_profiles")
        muscle_force_limits_n = {}
    if muscle_parameter_provenance is None:
        muscle_parameter_provenance = {}
    if not isinstance(muscle_parameter_provenance, dict):
        reasons.append("invalid_muscle_parameter_provenance")
        muscle_parameter_provenance = {}
    unverified_parameter_names = sorted(
        name for name in muscle_force_limits_n
        if not isinstance(muscle_parameter_provenance.get(name), dict)
        or muscle_parameter_provenance[name].get("calibration_status") != "validated"
    )
    source_type_counts = {"assumed": 0, "literature": 0, "measured": 0, "unknown": 0}
    for name in muscle_force_limits_n:
        evidence = muscle_parameter_provenance.get(name)
        source_type = evidence.get("source_type") if isinstance(evidence, dict) else None
        if source_type not in {"assumed", "literature", "measured"}:
            source_type_counts["unknown"] += 1
        else:
            source_type_counts[source_type] += 1
    if unverified_parameter_names:
        warnings.append("muscle_force_limits_include_unverified_parameters")
    warnings.append("safety_report_is_sandbox_only_not_real_world_clearance")

    if life_status not in {"IDLE", "ACTING"}:
        reasons.append("life_not_in_active_state")
    if autonomy_enabled is not False:
        reasons.append("autonomy_must_be_disabled")
    if simulation_status != "running":
        reasons.append("simulation_not_running")

    if body_state_freshness is not None:
        if (
            not isinstance(body_state_freshness, dict)
            or body_state_freshness.get("schema") != "digital-life.body-state-freshness.v1"
            or not isinstance(body_state_freshness.get("states"), dict)
        ):
            reasons.append("invalid_body_state_freshness_report")
        else:
            freshness_states = body_state_freshness["states"]
            for required_state in ("balance", "skeleton_pose"):
                state_report = freshness_states.get(required_state)
                if not isinstance(state_report, dict) or state_report.get("fresh") is not True:
                    reasons.append(f"{required_state}_observation_not_fresh")

    if not _valid_revision(current_pose_revision):
        reasons.append("invalid_pose_revision")
    expected_revision = plan.get("expected_pose_revision")
    if not _valid_revision(expected_revision):
        reasons.append("invalid_expected_pose_revision")
    elif _valid_revision(current_pose_revision) and current_pose_revision != expected_revision:
        reasons.append("stale_pose_revision")

    if not isinstance(balance_frame, dict):
        reasons.append("fresh_balance_observation_required")
    else:
        balance_revision = balance_frame.get("pose_revision")
        if not _valid_revision(balance_revision):
            reasons.append("invalid_balance_pose_revision")
        elif _valid_revision(current_pose_revision) and balance_revision != current_pose_revision:
            reasons.append("balance_observation_stale")
        if balance_frame.get("stable") is not True:
            reasons.append("body_balance_not_stable")
        margin = balance_frame.get("stability_margin_m")
        if not _finite_number(margin):
            reasons.append("invalid_balance_margin")
        elif margin < 0.01:
            reasons.append("insufficient_balance_margin")
        contacts = balance_frame.get("support_contacts")
        if not isinstance(contacts, list) or not contacts:
            reasons.append("no_support_contacts")

    excitations = plan.get("excitations")
    if not isinstance(excitations, dict) or not excitations:
        reasons.append("missing_muscle_excitations")
        excitations = {}
    peak_excitation = 0.0
    total_excitation = 0.0
    estimated_force_bound_n = 0.0
    for name, value in excitations.items():
        if not _finite_number(value) or value < 0:
            reasons.append("invalid_excitation_value")
            continue
        numeric_value = float(value)
        peak_excitation = max(peak_excitation, numeric_value)
        total_excitation += numeric_value
        force_limit = muscle_force_limits_n.get(name)
        if force_limit is None:
            reasons.append("muscle_profile_missing")
        elif not _finite_number(force_limit) or force_limit <= 0:
            reasons.append("invalid_muscle_force_limit")
        else:
            estimated_force_bound_n += float(force_limit) * numeric_value

    duration = plan.get("duration_seconds")
    if not _finite_number(duration) or duration <= 0:
        reasons.append("invalid_action_duration")
    elif duration > 0.25:
        reasons.append("action_duration_exceeds_safety_window")
    if peak_excitation > 0.35:
        reasons.append("peak_excitation_exceeds_safety_limit")
    if not math.isfinite(total_excitation):
        reasons.append("invalid_aggregate_excitation")
    elif total_excitation > 1.0:
        reasons.append("aggregate_excitation_exceeds_safety_limit")
    if not math.isfinite(estimated_force_bound_n):
        reasons.append("invalid_estimated_force_bound")
    elif estimated_force_bound_n > 1500.0:
        reasons.append("estimated_force_bound_exceeds_safety_limit")

    return {
        "schema": "digital-life.body-action-safety.v1",
        "reviewer": "deterministic_sandbox_safety_gate",
        "decision": "rejected" if reasons else "cleared_for_owner_review",
        "reasons": sorted(set(reasons)),
        "warnings": warnings,
        "metrics": {
            "pose_revision": current_pose_revision,
            "balance_margin_m": balance_frame.get("stability_margin_m") if isinstance(balance_frame, dict) else None,
            "peak_excitation": round(peak_excitation, 8),
            "aggregate_excitation": round(total_excitation, 8) if math.isfinite(total_excitation) else None,
            "estimated_isometric_force_bound_n": round(estimated_force_bound_n, 6) if math.isfinite(estimated_force_bound_n) else None,
            "duration_seconds": duration,
        },
        "safety_scope": "sandbox_only",
        "real_world_safety_clearance": False,
        "body_state_freshness": body_state_freshness,
        "muscle_parameter_evidence": {
            "source_type_counts": source_type_counts,
            "unverified_muscle_names": unverified_parameter_names,
            "all_force_limits_independently_calibrated": not unverified_parameter_names,
        },
        "execution_authorized": False,
        "hardware_execution": False,
    }


def require_body_action_safety(report: dict[str, Any]) -> None:
    if not isinstance(report, dict) or report.get("schema") != "digital-life.body-action-safety.v1":
        raise BodyActionSafetyError("A valid deterministic body-action safety report is required")
    if report.get("decision") != "cleared_for_owner_review":
        reasons = report.get("reasons") or ["safety_review_failed"]
        raise BodyActionSafetyError("Body action blocked by safety gate: " + ", ".join(reasons))
