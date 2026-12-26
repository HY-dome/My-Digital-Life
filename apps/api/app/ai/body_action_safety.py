"""Deterministic fail-closed safety gate for sandbox body action plans.

This gate is deliberately separate from language-model proposals. It evaluates
only persisted, typed state and never issues actuator commands.
"""
from __future__ import annotations

import math
from typing import Any


class BodyActionSafetyError(ValueError):
    """Raised when a body action plan fails its independent safety review."""


def evaluate_body_action_safety(
    plan: dict[str, Any], *,
    life_status: str,
    autonomy_enabled: bool,
    simulation_status: str,
    current_pose_revision: int,
    balance_frame: dict[str, Any] | None,
    muscle_force_limits_n: dict[str, float],
) -> dict[str, Any]:
    reasons: list[str] = []
    warnings: list[str] = []

    if life_status not in {"IDLE", "ACTING"}:
        reasons.append("life_not_in_active_state")
    if autonomy_enabled is not False:
        reasons.append("autonomy_must_be_disabled")
    if simulation_status != "running":
        reasons.append("simulation_not_running")
    if isinstance(current_pose_revision, bool) or not isinstance(current_pose_revision, int):
        reasons.append("invalid_pose_revision")
    elif current_pose_revision != plan.get("expected_pose_revision"):
        reasons.append("stale_pose_revision")

    if not isinstance(balance_frame, dict):
        reasons.append("fresh_balance_observation_required")
    else:
        if balance_frame.get("pose_revision") != current_pose_revision:
            reasons.append("balance_observation_stale")
        if balance_frame.get("stable") is not True:
            reasons.append("body_balance_not_stable")
        margin = balance_frame.get("stability_margin_m")
        if isinstance(margin, bool) or not isinstance(margin, (int, float)) or not math.isfinite(float(margin)):
            reasons.append("invalid_balance_margin")
        elif margin < 0.01:
            reasons.append("insufficient_balance_margin")
        if not isinstance(balance_frame.get("support_contacts"), list) or not balance_frame["support_contacts"]:
            reasons.append("no_support_contacts")

    excitations = plan.get("excitations")
    if not isinstance(excitations, dict) or not excitations:
        reasons.append("missing_muscle_excitations")
        excitations = {}
    peak_excitation = 0.0
    total_excitation = 0.0
    estimated_force_bound_n = 0.0
    for name, value in excitations.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            reasons.append("invalid_excitation_value")
            continue
        peak_excitation = max(peak_excitation, float(value))
        total_excitation += float(value)
        force_limit = muscle_force_limits_n.get(name)
        if force_limit is None:
            reasons.append("muscle_profile_missing")
        elif isinstance(force_limit, bool) or not isinstance(force_limit, (int, float)) or not math.isfinite(float(force_limit)) or force_limit <= 0:
            reasons.append("invalid_muscle_force_limit")
        else:
            estimated_force_bound_n += float(force_limit) * float(value)

    duration = plan.get("duration_seconds")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(float(duration)):
        reasons.append("invalid_action_duration")
    elif duration > 0.25:
        reasons.append("action_duration_exceeds_safety_window")
    if peak_excitation > 0.35:
        reasons.append("peak_excitation_exceeds_safety_limit")
    if total_excitation > 1.0:
        reasons.append("aggregate_excitation_exceeds_safety_limit")
    if estimated_force_bound_n > 1500.0:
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
            "aggregate_excitation": round(total_excitation, 8),
            "estimated_isometric_force_bound_n": round(estimated_force_bound_n, 6),
            "duration_seconds": duration,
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
