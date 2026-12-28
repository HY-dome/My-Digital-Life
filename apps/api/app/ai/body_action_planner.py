"""用于沙盒身体控制的确定性、审核门禁动作计划。

Plans contain only bounded muscle excitation values. They never execute control,
write hardware commands, or interpret arbitrary natural-language instructions.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any


class BodyActionPlanError(ValueError):
    """当沙盒身体动作提案无效时抛出。"""


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BodyActionPlanError(f"{label} must be a finite number")
    try:
        normalized = float(value)
    except (OverflowError, ValueError):
        raise BodyActionPlanError(f"{label} must be a finite number") from None
    if not math.isfinite(normalized):
        raise BodyActionPlanError(f"{label} must be a finite number")
    return normalized


def build_body_action_plan(
    *, entity_id: str, simulation_id: str, rig_id: str,
    muscle_profiles: list[dict], excitations: dict[str, float],
    expected_pose_revision: int, delta_seconds: float, steps: int,
    source: str = "owner_or_agent_review",
    goal_id: str | None = None,
    expected_goal_progress: float | None = None,
    goal_progress_delta: float | None = None,
) -> dict:
    """生成规范化预览；调用方必须先持久化并完成审核，之后才能进入执行流程。"""
    if not all(isinstance(value, str) and value.strip() and len(value) <= 128
               for value in (entity_id, simulation_id, rig_id)):
        raise BodyActionPlanError("Entity, simulation and rig identifiers are required")
    if isinstance(expected_pose_revision, bool) or not isinstance(expected_pose_revision, int) or expected_pose_revision < 0:
        raise BodyActionPlanError("expected_pose_revision must be a non-negative integer")
    dt = _finite_number(delta_seconds, "delta_seconds")
    if not 0.001 <= dt <= 0.05:
        raise BodyActionPlanError("delta_seconds must be between 0.001 and 0.05 seconds")
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 20:
        raise BodyActionPlanError("steps must be an integer between 1 and 20")
    if not isinstance(source, str) or source not in {"owner_or_agent_review", "owner_directed"}:
        raise BodyActionPlanError("Unsupported action proposal source")
    if not isinstance(muscle_profiles, list) or len(muscle_profiles) > 256:
        raise BodyActionPlanError("muscle_profiles must be a bounded list")
    known = set()
    for profile in muscle_profiles:
        if not isinstance(profile, dict):
            raise BodyActionPlanError("Every muscle profile must be an object")
        muscle_id = profile.get("name")
        if not isinstance(muscle_id, str) or not muscle_id or len(muscle_id) > 128 or muscle_id in known:
            raise BodyActionPlanError("Muscle profile names must be unique non-empty strings")
        known.add(muscle_id)
    if not isinstance(excitations, dict) or not 1 <= len(excitations) <= 64:
        raise BodyActionPlanError("excitations must target 1 to 64 configured muscles")
    if any(not isinstance(muscle_id, str) for muscle_id in excitations):
        raise BodyActionPlanError("Excitation keys must be muscle identifier strings")
    normalized = {}
    for muscle_id, raw_value in sorted(excitations.items()):
        if muscle_id not in known:
            raise BodyActionPlanError(f"Muscle {muscle_id!r} is not configured on this rig")
        value = _finite_number(raw_value, f"excitation[{muscle_id}]")
        if not 0.0 <= value <= 1.0:
            raise BodyActionPlanError("Muscle excitation must be between 0 and 1")
        normalized[muscle_id] = round(value, 8)
    goal_contract = None
    if goal_id is not None or expected_goal_progress is not None or goal_progress_delta is not None:
        if not isinstance(goal_id, str) or not goal_id.strip() or len(goal_id) > 36:
            raise BodyActionPlanError("A valid goal_id is required when linking goal progress")
        if expected_goal_progress is None or goal_progress_delta is None:
            raise BodyActionPlanError("Goal progress baseline and delta must be supplied together")
        expected_progress = _finite_number(expected_goal_progress, "expected_goal_progress")
        progress_delta = _finite_number(goal_progress_delta, "goal_progress_delta")
        if not 0.0 <= expected_progress < 1.0:
            raise BodyActionPlanError("Expected goal progress must be between 0 and less than 1")
        if not 0.0 < progress_delta <= 1.0 or expected_progress + progress_delta > 1.0 + 1e-9:
            raise BodyActionPlanError("Goal progress delta must be positive and cannot exceed 100 percent")
        goal_contract = {
            "goal_id": goal_id,
            "expected_progress": round(expected_progress, 8),
            "progress_delta": round(progress_delta, 8),
        }

    plan = {
        "schema": "digital-life.body-action-plan.v1",
        "entity_id": entity_id, "simulation_id": simulation_id, "rig_id": rig_id,
        "expected_pose_revision": expected_pose_revision,
        "delta_seconds": dt, "steps": steps,
        "duration_seconds": round(dt * steps, 8),
        "source": source,
        "control": "muscle_excitation",
        "excitations": normalized,
        "goal_progress": goal_contract,
        "execution_status": "preview_only_requires_explicit_approval",
        "hardware_execution": False,
    }
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False)
    plan["plan_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return plan


def verify_body_action_approval(
    plan: dict, *, approved_plan_sha256: str, current_pose_revision: int,
    simulation_status: str, life_status: str,
) -> dict:
    """校验指定计划的审批记录和当前沙盒状态；此函数本身不执行计划。"""
    if not isinstance(plan, dict) or plan.get("schema") != "digital-life.body-action-plan.v1":
        raise BodyActionPlanError("Unsupported body action plan")
    digest = plan.get("plan_sha256")
    unsigned_plan = {key: value for key, value in plan.items() if key != "plan_sha256"}
    canonical = json.dumps(unsigned_plan, sort_keys=True, separators=(",", ":"), allow_nan=False)
    actual_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if not isinstance(digest, str) or len(digest) != 64 or digest != actual_digest or approved_plan_sha256 != digest:
        raise BodyActionPlanError("Explicit approval must match the intact, exact plan hash")
    if isinstance(current_pose_revision, bool) or not isinstance(current_pose_revision, int) or current_pose_revision < 0:
        raise BodyActionPlanError("current_pose_revision must be a non-negative integer")
    if current_pose_revision != plan.get("expected_pose_revision"):
        raise BodyActionPlanError("Body pose revision changed; action plan is stale")
    if simulation_status != "running" or life_status in {"PAUSED", "STOPPED"}:
        raise BodyActionPlanError("Life and simulation must both be in an active state")
    if plan.get("hardware_execution") is not False or plan.get("execution_status") != "preview_only_requires_explicit_approval":
        raise BodyActionPlanError("Plan is not a sandbox preview")
    return {"approved": True, "plan_sha256": digest, "execution_authorized": False,
            "next_step": "persist_approval_and_revalidate_before_sandbox_execution"}
