"""Integrated, durable cognition cycle for one digital-life entity."""

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .agents import AgentRole, AgentRun, AgentRunner, AgentTask
from .context import build_cognition_context
from .cognition_safety import evaluate_cognition_action_safety
from .router import ModelRouter
from ..models import AgentCycleRecord, AgentProposalRecord, AgentProposalReviewRecord


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CognitionCycle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cycle_id: str
    entity_id: str
    objective: str
    context_snapshot: dict[str, Any]
    runs: list[AgentRun]
    status: str = "completed"
    requires_human_review: bool = True
    side_effects_performed: bool = False
    deterministic_safety_review: dict[str, Any]


class CognitionService:
    """Run proposal-only agents and persist an audit trail after each role."""

    PIPELINE: tuple[AgentRole, ...] = ("perception", "memory", "planner", "safety")

    def __init__(self, router: ModelRouter, *, model_by_role: dict[str, str]) -> None:
        self.runner = AgentRunner(router, model_by_role=model_by_role)

    async def run_cycle(
        self,
        db: Session,
        *,
        entity_id: str,
        objective: str,
        observations: dict[str, Any] | None = None,
        outcome: dict[str, Any] | None = None,
    ) -> CognitionCycle:
        if not objective.strip() or len(objective) > 2_000:
            raise ValueError("objective must contain 1 to 2000 characters")
        observations = observations or {}
        outcome = outcome or {}
        for label, value in (("observations", observations), ("outcome", outcome)):
            try:
                encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{label} must be JSON-serializable") from exc
            if len(encoded) > 8_000:
                raise ValueError(f"{label} exceeds the 8000-character limit")

        snapshot = build_cognition_context(db, entity_id=entity_id, objective=objective)
        cycle_id = str(uuid4())
        cycle_record = AgentCycleRecord(
            cycle_id=cycle_id,
            entity_id=entity_id,
            objective=objective,
            status="running",
            context_snapshot=snapshot,
            observations=observations,
            outcome=outcome,
            started_at=_utc_now(),
        )
        db.add(cycle_record)
        db.commit()

        context = {
            "cognition_snapshot": snapshot,
            "observations": observations,
            "outcome": outcome,
            "cycle_contract": {
                "database_snapshot_is_read_only": True,
                "proposals_require_human_review": True,
                "body_execution_enabled": False,
                "memory_writes_enabled": False,
                "goal_or_drive_updates_enabled": False,
            },
        }
        roles = list(self.PIPELINE)
        if outcome:
            roles.append("reflection")

        runs: list[AgentRun] = []
        active_role: AgentRole = roles[0]
        active_ordinal = 0
        try:
            for ordinal, role in enumerate(roles):
                active_role = role
                active_ordinal = ordinal
                task = AgentTask(
                    entity_id=entity_id,
                    role=role,
                    objective=objective,
                    context={
                        **context,
                        "prior_proposals": [run.proposal.model_dump() for run in runs],
                    },
                )
                run = await self.runner.run(task)
                runs.append(run)
                if role == "planner":
                    safety_review = evaluate_cognition_action_safety(
                        run.proposal.model_dump(mode="json"),
                        context=context,
                    )
                    context["deterministic_safety_review"] = safety_review
                    cycle_record.context_snapshot = {
                        **snapshot,
                        "deterministic_safety_review": safety_review,
                    }
                    db.add(cycle_record)
                    db.commit()
                db.add(AgentProposalRecord(
                    proposal_id=str(uuid4()),
                    cycle_id=cycle_id,
                    entity_id=entity_id,
                    ordinal=ordinal,
                    role=role,
                    status="completed",
                    provider=run.provider,
                    model=run.model,
                    request_id=run.request_id,
                    duration_ms=run.duration_ms,
                    usage=run.usage,
                    proposal=run.proposal.model_dump(mode="json"),
                    review_status="pending",
                    created_at=_utc_now(),
                ))
                db.commit()
        except Exception as exc:
            db.rollback()
            cycle_record = db.get(AgentCycleRecord, cycle_id)
            if cycle_record is None:
                raise RuntimeError("Cognition audit cycle disappeared during failure handling") from exc
            cycle_record.status = "failed"
            cycle_record.error = f"role={active_role}; error_type={type(exc).__name__}; details_redacted=true"
            cycle_record.finished_at = _utc_now()
            db.add(AgentProposalRecord(
                proposal_id=str(uuid4()),
                cycle_id=cycle_id,
                entity_id=entity_id,
                ordinal=active_ordinal,
                role=active_role,
                status="failed",
                model=self.runner.model_by_role.get(active_role),
                error="Agent step failed; raw exception details are intentionally redacted.",
                review_status="not_applicable",
                review_note="No proposal was produced for this failed role.",
                reviewed_by="system",
                reviewed_at=_utc_now(),
                created_at=_utc_now(),
            ))
            db.commit()
            raise

        cycle_record.status = "completed"
        cycle_record.finished_at = _utc_now()
        db.commit()
        return CognitionCycle(
            cycle_id=cycle_id,
            entity_id=entity_id,
            objective=objective,
            context_snapshot=cycle_record.context_snapshot,
            runs=runs,
            status="completed",
            deterministic_safety_review=context.get("deterministic_safety_review", {
                "schema": "digital-life.cognition-action-safety.v1",
                "decision": "needs_more_observation",
                "missing_evidence": ["planner_review_not_completed"],
                "execution_authorized": False,
                "plan_creation_authorized": False,
            }),
        )


def read_cycle_audit(db: Session, *, entity_id: str, cycle_id: str) -> dict[str, Any] | None:
    """Read one cycle audit, strictly scoped to the owning life entity."""
    cycle = db.scalar(
        select(AgentCycleRecord)
        .options(selectinload(AgentCycleRecord.proposals))
        .where(
            AgentCycleRecord.cycle_id == cycle_id,
            AgentCycleRecord.entity_id == entity_id,
        )
    )
    if cycle is None:
        return None
    return {
        "cycle_id": cycle.cycle_id,
        "entity_id": cycle.entity_id,
        "objective": cycle.objective,
        "status": cycle.status,
        "context_snapshot": cycle.context_snapshot,
        "deterministic_safety_review": cycle.context_snapshot.get("deterministic_safety_review"),
        "observations": cycle.observations,
        "outcome": cycle.outcome,
        "error": cycle.error,
        "started_at": cycle.started_at,
        "finished_at": cycle.finished_at,
        "reviews": [
            {
                "review_id": item.review_id,
                "proposal_id": item.proposal_id,
                "reviewer_id": item.reviewer_id,
                "decision": item.decision,
                "note": item.note,
                "created_at": item.created_at,
            }
            for item in db.scalars(
                select(AgentProposalReviewRecord)
                .where(AgentProposalReviewRecord.entity_id == entity_id)
                .where(AgentProposalReviewRecord.proposal_id.in_([p.proposal_id for p in cycle.proposals]))
                .order_by(AgentProposalReviewRecord.created_at)
            ).all()
        ],
        "proposals": [
            {
                "proposal_id": item.proposal_id,
                "ordinal": item.ordinal,
                "role": item.role,
                "status": item.status,
                "provider": item.provider,
                "model": item.model,
                "request_id": item.request_id,
                "duration_ms": item.duration_ms,
                "usage": item.usage,
                "proposal": item.proposal,
                "error": item.error,
                "review_status": item.review_status,
                "reviewed_by": item.reviewed_by,
                "review_note": item.review_note,
                "reviewed_at": item.reviewed_at,
                "created_at": item.created_at,
            }
            for item in cycle.proposals
        ],
    }
