"""Integrated, read-only cognition cycle for one digital-life entity.

This service connects persisted life context to the proposal-only agent pipeline.
It deliberately does not persist agent output, mutate drives/goals/memories, approve
plans, or execute body actions. Those capabilities require separate audited services.
"""

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .agents import AgentCoordinator, AgentRole, AgentRun, AgentRunner
from .context import build_cognition_context
from .router import ModelRouter


class CognitionCycle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str
    objective: str
    context_snapshot: dict[str, Any]
    runs: list[AgentRun]
    requires_human_review: bool = True
    side_effects_performed: bool = False


class CognitionService:
    """Assemble authoritative context and run a fixed-order cognitive review."""

    PIPELINE: tuple[AgentRole, ...] = (
        "perception",
        "memory",
        "planner",
        "safety",
    )

    def __init__(self, router: ModelRouter, *, model_by_role: dict[str, str]) -> None:
        self.runner = AgentRunner(router, model_by_role=model_by_role)
        self.coordinator = AgentCoordinator(self.runner)

    async def run_cycle(
        self,
        db: Session,
        *,
        entity_id: str,
        objective: str,
        observations: dict[str, Any] | None = None,
        outcome: dict[str, Any] | None = None,
    ) -> CognitionCycle:
        """Run a bounded cognition pass using a read-only database snapshot.

        Reflection is included only when a concrete outcome is supplied. This
        prevents the agent from inventing an outcome for an action that never ran.
        """
        observations = observations or {}
        outcome = outcome or {}
        for label, value in (("observations", observations), ("outcome", outcome)):
            try:
                encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{label} must be JSON-serializable") from exc
            if len(encoded) > 8_000:
                raise ValueError(f"{label} exceeds the 8000-character limit")

        snapshot = build_cognition_context(
            db,
            entity_id=entity_id,
            objective=objective,
        )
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

        runs = await self.coordinator.run_sequence(
            entity_id=entity_id,
            objective=objective,
            roles=roles,
            context=context,
        )
        return CognitionCycle(
            entity_id=entity_id,
            objective=objective,
            context_snapshot=snapshot,
            runs=runs,
        )
