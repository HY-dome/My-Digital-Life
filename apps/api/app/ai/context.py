"""Deterministic, provenance-aware context assembly for cognitive agents."""

import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DriveStateRecord, GoalRecord, LifeRecord, MemoryConsolidationCandidateRecord
from .memory_retrieval import retrieve_hybrid_memories


class CognitionContextError(ValueError):
    """Raised when context cannot be safely assembled for a life entity."""


def _terms(value: str) -> set[str]:
    lowered = value.casefold()
    terms = set(re.findall(r"[a-z0-9_]{2,}", lowered))
    for phrase in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(phrase) == 1:
            terms.add(phrase)
        else:
            terms.update(phrase[index:index + 2] for index in range(len(phrase) - 1))
    return terms


def _memory_relevance(memory: MemoryRecord, objective_terms: set[str]) -> float:
    memory_terms = _terms(memory.content)
    overlap = (
        len(memory_terms & objective_terms) / len(objective_terms)
        if objective_terms else 0.0
    )
    return round(
        0.55 * float(memory.importance)
        + 0.20 * float(memory.confidence)
        + 0.25 * overlap,
        6,
    )


def build_cognition_context(
    db: Session,
    *,
    entity_id: str,
    objective: str,
    memory_limit: int = 8,
    goal_limit: int = 8,
    query_embedding: list[float] | None = None,
    embedding_provider: str | None = None,
    embedding_model: str | None = None,
) -> dict:
    """Build a read-only context snapshot scoped to exactly one life entity."""
    if not objective.strip() or len(objective) > 2000:
        raise CognitionContextError("Objective must contain 1 to 2000 characters")
    if not 1 <= memory_limit <= 12 or not 1 <= goal_limit <= 12:
        raise CognitionContextError("Context limits must be between 1 and 12")

    life = db.get(LifeRecord, entity_id)
    if life is None:
        raise CognitionContextError("Digital life not found")

    now = datetime.now(timezone.utc)
    try:
        memory_retrieval = retrieve_hybrid_memories(
            db,
            entity_id=entity_id,
            objective=objective,
            limit=memory_limit,
            pool_limit=100,
            query_embedding=query_embedding,
            provider=embedding_provider,
            model=embedding_model,
        )
    except ValueError as exc:
        raise CognitionContextError(str(exc)) from exc
    relevant_memories = memory_retrieval["memories"]

    goals = db.scalars(
        select(GoalRecord).where(
            GoalRecord.entity_id == entity_id,
            GoalRecord.status.in_({"proposed", "active"}),
        ).order_by(GoalRecord.priority.desc(), GoalRecord.created_at.desc()).limit(goal_limit)
    ).all()

    pending_candidates = db.scalars(
        select(MemoryConsolidationCandidateRecord).where(
            MemoryConsolidationCandidateRecord.entity_id == entity_id,
            MemoryConsolidationCandidateRecord.status == "pending",
        ).order_by(MemoryConsolidationCandidateRecord.created_at.desc()).limit(8)
    ).all()
    drives = db.get(DriveStateRecord, entity_id)
    drive_snapshot = {
        "energy_need": float(drives.energy_need) if drives else 0.2,
        "social_need": float(drives.social_need) if drives else 0.2,
        "safety_need": float(drives.safety_need) if drives else 0.1,
        "comfort_need": float(drives.comfort_need) if drives else 0.15,
        "curiosity_drive": float(drives.curiosity_drive) if drives else 0.5,
        "competence_drive": float(drives.competence_drive) if drives else 0.4,
        "revision": drives.revision if drives else 0,
    }

    return {
        "life": {
            "entity_id": life.entity_id,
            "status": life.status,
            "autonomy_enabled": life.autonomy_enabled,
            "execution_status": life.execution_status,
            "revision": life.revision,
        },
        "drives": drive_snapshot,
        "relevant_memories": relevant_memories,
        "candidate_goals": [
            {
                "goal_id": goal.goal_id,
                "title": goal.title,
                "category": goal.category,
                "priority": float(goal.priority),
                "status": goal.status,
                "progress": float(goal.progress),
            }
            for goal in goals
        ],
        "pending_memory_candidates": [
            {
                "candidate_id": item.candidate_id,
                "content": item.content,
                "source_memory_ids": item.source_memory_ids,
                "evidence_count": item.evidence_count,
                "confidence": float(item.confidence),
                "verification_state": "pending_review_not_a_fact",
            }
            for item in pending_candidates
        ],
        "provenance": {
            "memory_selection": memory_retrieval["retrieval"]["mode"],
            "memory_retrieval": memory_retrieval["retrieval"],
            "memory_candidate_limit": 100,
            "expired_and_archived_memories_excluded": True,
            "goal_statuses_included": ["proposed", "active"],
            "database_reads_only": True,
            "pending_memory_candidates_are_not_asserted_facts": True,
        },
    }
