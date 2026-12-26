"""Deterministic review of high-level cognition proposals.

This is an evidence gate for draft-plan creation, not an execution authority.
Physical actions remain subject to the separate body-action gate and owner approval.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any


MOTION_ACTIONS = frozenset({"WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"})
MAX_BODY_OBSERVATION_AGE = timedelta(seconds=60)


def _fresh_timezone_aware_timestamp(value: Any, *, now: datetime) -> bool:
    if not isinstance(value, str):
        return False
    try:
        observed_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if observed_at.tzinfo is None or observed_at.utcoffset() is None:
        return False
    age = now - observed_at.astimezone(timezone.utc)
    return timedelta(0) <= age <= MAX_BODY_OBSERVATION_AGE


def cognition_proposal_sha256(proposal: dict[str, Any]) -> str:
    canonical = json.dumps(
        proposal, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


SUPPORTED_ACTIONS = frozenset({
    "IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK",
    "THINK", "RECALL_MEMORY", "OBSERVE", "ASK_USER", "WAIT", "SPEAK",
})


def evaluate_cognition_action_safety(
    proposal: dict[str, Any], *, context: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return a fail-closed evidence report for a planner proposal."""
    now = now or datetime.now(timezone.utc)
    blockers: list[str] = []
    missing: list[str] = []
    proposal_sha256 = None
    warnings: list[str] = []

    if not isinstance(proposal, dict) or proposal.get("role") != "planner":
        blockers.append("planner_proposal_required")
        proposal = {}

    if proposal.get("requires_human_review") is not True:
        blockers.append("human_review_contract_required")
    if proposal.get("side_effects_allowed") is not False:
        blockers.append("proposal_must_not_allow_side_effects")
    try:
        proposal_sha256 = cognition_proposal_sha256(proposal)
    except (TypeError, ValueError):
        blockers.append("planner_proposal_not_json_serializable")

    snapshot = context.get("cognition_snapshot")
    if not isinstance(snapshot, dict):
        missing.append("cognition_snapshot_unavailable")
        snapshot = {}
    life = snapshot.get("life")
    if not isinstance(life, dict):
        missing.append("life_state_unavailable")
        life = {}
    else:
        if life.get("status") not in {"IDLE", "ACTING"}:
            blockers.append("life_not_in_active_state")
        if life.get("autonomy_enabled") is not False:
            blockers.append("autonomy_must_remain_disabled")

    steps = proposal.get("plan_steps")
    if not isinstance(steps, list):
        blockers.append("invalid_plan_steps")
        steps = []
    if not steps:
        blockers.append("planner_proposal_has_no_steps")
    actions: list[str] = []
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("action"), str):
            blockers.append("invalid_plan_step")
            continue
        action = step["action"].upper()
        actions.append(action)
        if action not in SUPPORTED_ACTIONS:
            blockers.append("unsupported_action:" + action)

    motion_actions = sorted(set(actions).intersection(MOTION_ACTIONS))
    body_evidence: list[dict[str, Any]] = []
    if motion_actions:
        world = snapshot.get("simulation_world")
        if not isinstance(world, dict) or not world.get("simulation_id"):
            missing.append("active_simulation_required_for_motion")
        bodies = snapshot.get("articulated_bodies")
        if not isinstance(bodies, list) or not bodies:
            missing.append("articulated_body_required_for_motion")
            bodies = []
        suitable_body = False
        for body in bodies:
            if not isinstance(body, dict):
                continue
            perception = body.get("body_perception")
            if not isinstance(perception, dict):
                continue
            balance = perception.get("balance_observation")
            pose_revision = perception.get("pose_revision")
            if (
                perception.get("observation_status") != "available"
                or isinstance(pose_revision, bool)
                or not isinstance(pose_revision, int)
                or pose_revision < 0
            ):
                continue
            if not _fresh_timezone_aware_timestamp(perception.get("observed_at"), now=now):
                missing.append("fresh_body_observation_required")
                continue
            if not isinstance(balance, dict) or balance.get("status") != "available":
                continue
            balance_revision = balance.get("pose_revision")
            if (
                isinstance(balance_revision, bool)
                or not isinstance(balance_revision, int)
                or balance_revision < 0
                or balance_revision != pose_revision
            ):
                continue
            if balance.get("stable") is not True:
                blockers.append("body_balance_not_stable")
                continue
            margin = balance.get("stability_margin_m")
            if not _finite_number(margin):
                missing.append("valid_balance_margin_required")
                continue
            if margin < 0.01:
                blockers.append("insufficient_balance_margin")
                continue
            suitable_body = True
            body_evidence.append({
                "rig_id": body.get("rig_id"),
                "pose_revision": pose_revision,
                "balance_margin_m": float(margin),
                "balance_stable": True,
            })
        if not suitable_body and not blockers:
            missing.append("current_stable_body_observation_required")

    decision = (
        "blocked" if blockers
        else "needs_more_observation" if missing
        else "cleared_for_owner_review"
    )
    return {
        "schema": "digital-life.cognition-action-safety.v1",
        "reviewer": "deterministic_cognition_evidence_gate",
        "decision": decision,
        "proposal_sha256": proposal_sha256,
        "actions": actions,
        "motion_actions": motion_actions,
        "blockers": sorted(set(blockers)),
        "missing_evidence": sorted(set(missing)),
        "warnings": warnings,
        "body_evidence": body_evidence,
        "execution_authorized": False,
        "plan_creation_authorized": decision == "cleared_for_owner_review",
        "interpretation_limits": [
            "This report only gates creation of an owner-reviewed draft plan.",
            "It does not authorize execution or replace the body-action safety gate.",
            "A stable sandbox balance estimate is not validated human safety evidence.",
        ],
    }
