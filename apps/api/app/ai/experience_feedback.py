"""Deterministic, provenance-gated feedback from simulated experiences.

Only allowlisted simulator events can update drives or goal progress. No model
output is accepted as an event, and every accepted event is idempotently audited.
"""

import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    DriveEventRecord,
    DriveStateRecord,
    ExperienceFeedbackRecord,
    GoalRecord,
    LifeRecord,
)


DRIVE_FIELDS = (
    "energy_need",
    "social_need",
    "safety_need",
    "comfort_need",
    "curiosity_drive",
    "competence_drive",
)

# Deltas are deliberately small, bounded and deterministic.
EVENT_RULES: dict[str, dict[str, float]] = {
    "rest_completed": {"energy_need": -0.18, "comfort_need": -0.06},
    "social_interaction_positive": {"social_need": -0.15, "comfort_need": -0.03},
    "social_interaction_negative": {"social_need": 0.12, "safety_need": 0.05},
    "hazard_detected": {"safety_need": 0.20},
    "hazard_resolved": {"safety_need": -0.12},
    "exploration_completed": {"curiosity_drive": -0.10, "competence_drive": 0.04},
    "learning_completed": {"curiosity_drive": -0.06, "competence_drive": 0.12},
    "task_failed": {"competence_drive": -0.08, "safety_need": 0.04},
    "goal_step_completed": {"competence_drive": 0.04},
}


class ExperienceFeedbackError(ValueError):
    """Raised when simulator feedback is incomplete or not safely applicable."""


def _snapshot(state: DriveStateRecord) -> dict[str, float]:
    return {field: round(float(getattr(state, field)), 6) for field in DRIVE_FIELDS}


def apply_simulated_experience(
    db: Session,
    *,
    entity_id: str,
    external_event_id: str,
    event_type: str,
    evidence: dict,
    goal_id: str | None = None,
    progress_delta: float | None = None,
) -> dict:
    """Apply one verified simulator event once and persist its complete audit."""
    if not isinstance(external_event_id, str) or not external_event_id.strip() or len(external_event_id) > 128:
        raise ExperienceFeedbackError("A stable external_event_id of 1 to 128 characters is required")
    if not isinstance(event_type, str) or event_type not in EVENT_RULES:
        raise ExperienceFeedbackError("Unsupported simulation event type")
    if not isinstance(evidence, dict):
        raise ExperienceFeedbackError("Evidence must be a JSON object")
    try:
        encoded_evidence = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ExperienceFeedbackError("Evidence must be finite JSON data") from exc
    if len(encoded_evidence) > 4000:
        raise ExperienceFeedbackError("Evidence exceeds the 4000-character limit")
    simulation_id = evidence.get("simulation_id")
    observation_ids = evidence.get("observation_ids")
    if not isinstance(simulation_id, str) or not simulation_id.strip() or len(simulation_id) > 128:
        raise ExperienceFeedbackError("Evidence must identify its simulation_id")
    if (
        not isinstance(observation_ids, list)
        or not 1 <= len(observation_ids) <= 10
        or any(not isinstance(item, str) or not item or len(item) > 128 for item in observation_ids)
        or len(set(observation_ids)) != len(observation_ids)
    ):
        raise ExperienceFeedbackError("Evidence must include 1 to 10 unique observation_ids")

    is_goal_step = event_type == "goal_step_completed"
    if is_goal_step:
        if not isinstance(goal_id, str) or not goal_id:
            raise ExperienceFeedbackError("A goal_step_completed event requires a goal_id")
        if isinstance(progress_delta, bool) or not isinstance(progress_delta, (int, float)) or not 0 < progress_delta <= 0.25:
            raise ExperienceFeedbackError("Verified progress_delta must be greater than 0 and at most 0.25")
    elif goal_id is not None or progress_delta is not None:
        raise ExperienceFeedbackError("Only goal_step_completed may update goal progress")

    if db.get(LifeRecord, entity_id) is None:
        raise ExperienceFeedbackError("Digital life not found")

    normalized_evidence = json.loads(encoded_evidence)
    existing = db.scalar(select(ExperienceFeedbackRecord).where(
        ExperienceFeedbackRecord.entity_id == entity_id,
        ExperienceFeedbackRecord.external_event_id == external_event_id,
    ))
    if existing is not None:
        same_payload = (
            existing.event_type == event_type
            and existing.evidence == normalized_evidence
            and existing.goal_id == goal_id
            and existing.goal_progress_delta == float(progress_delta)
            and existing.goal_progress_after is not None
            and is_goal_step
        ) if is_goal_step else (
            existing.event_type == event_type
            and existing.evidence == normalized_evidence
            and existing.goal_id is None
        )
        if not same_payload:
            raise ExperienceFeedbackError("external_event_id was already used for a different event")
        return {
            "feedback_id": existing.feedback_id,
            "entity_id": existing.entity_id,
            "external_event_id": existing.external_event_id,
            "event_type": existing.event_type,
            "source": existing.source,
            "drive_before": existing.drive_before,
            "drive_after": existing.drive_after,
            "goal_id": existing.goal_id,
            "goal_progress_before": existing.goal_progress_before,
            "goal_progress_after": existing.goal_progress_after,
            "goal_progress_delta": existing.goal_progress_delta,
            "rules_applied": existing.rules_applied,
            "created_at": existing.created_at,
            "duplicate": True,
        }

    goal = None
    goal_before = None
    goal_after = None
    if is_goal_step:
        goal = db.scalar(select(GoalRecord).where(
            GoalRecord.goal_id == goal_id,
            GoalRecord.entity_id == entity_id,
        ).with_for_update())
        if goal is None:
            raise ExperienceFeedbackError("Goal not found for this life entity")
        if goal.status != "active":
            raise ExperienceFeedbackError("Only active goals can receive simulated progress")
        goal_before = round(float(goal.progress), 6)
        goal_after = round(min(1.0, goal_before + float(progress_delta)), 6)

    drives = db.scalar(select(DriveStateRecord).where(
        DriveStateRecord.entity_id == entity_id,
    ).with_for_update())
    if drives is None:
        drives = DriveStateRecord(entity_id=entity_id)
        db.add(drives)
        db.flush()

    before = _snapshot(drives)
    applied: dict[str, float] = {}
    for field, delta in EVENT_RULES[event_type].items():
        old_value = before[field]
        new_value = round(max(0.0, min(1.0, old_value + delta)), 6)
        setattr(drives, field, new_value)
        applied[field] = round(new_value - old_value, 6)
    drives.revision += 1
    drives.updated_at = datetime.now(timezone.utc)
    after = _snapshot(drives)

    if goal is not None:
        goal.progress = goal_after
        if goal.progress >= 1.0:
            goal.status = "completed"
        goal.updated_at = datetime.now(timezone.utc)

    created_at = datetime.now(timezone.utc)
    feedback = ExperienceFeedbackRecord(
        feedback_id=str(uuid4()),
        entity_id=entity_id,
        external_event_id=external_event_id,
        event_type=event_type,
        source="simulation",
        goal_id=goal_id,
        evidence=normalized_evidence,
        drive_before=before,
        drive_after=after,
        goal_progress_before=goal_before,
        goal_progress_after=goal_after,
        goal_progress_delta=float(progress_delta) if is_goal_step else None,
        rules_applied=applied,
        created_at=created_at,
    )
    db.add(feedback)
    db.add(DriveEventRecord(
        event_id=str(uuid4()),
        entity_id=entity_id,
        revision=drives.revision,
        reason=f"simulated experience: {event_type}",
        source="simulation",
        changes=applied,
        snapshot=after,
        created_at=created_at,
    ))
    db.commit()
    db.refresh(feedback)
    return {
        "feedback_id": feedback.feedback_id,
        "entity_id": entity_id,
        "external_event_id": external_event_id,
        "event_type": event_type,
        "source": "simulation",
        "drive_before": before,
        "drive_after": after,
        "goal_id": goal_id,
        "goal_progress_before": goal_before,
        "goal_progress_after": goal_after,
        "goal_progress_delta": float(progress_delta) if is_goal_step else None,
        "rules_applied": applied,
        "created_at": feedback.created_at,
        "duplicate": False,
    }
