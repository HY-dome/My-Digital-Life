"""Deterministic, provenance-aware context assembly for cognitive agents."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DriveStateRecord, ExperienceFeedbackRecord, GoalRecord, LifeRecord, MemoryConsolidationCandidateRecord
from .memory_retrieval import retrieve_hybrid_memories


class CognitionContextError(ValueError):
    """Raised when context cannot be safely assembled for a life entity."""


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
    recent_experiences = db.scalars(
        select(ExperienceFeedbackRecord).where(
            ExperienceFeedbackRecord.entity_id == entity_id,
        ).order_by(ExperienceFeedbackRecord.created_at.desc()).limit(8)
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
        "recent_simulated_experiences": [
            {
                "feedback_id": item.feedback_id,
                "event_type": item.event_type,
                "source": item.source,
                "evidence": item.evidence,
                "drive_before": item.drive_before,
                "drive_after": item.drive_after,
                "goal_id": item.goal_id,
                "goal_progress_before": item.goal_progress_before,
                "goal_progress_after": item.goal_progress_after,
                "rules_applied": item.rules_applied,
            }
            for item in recent_experiences
        ],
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
            "recent_experience_limit": 8,
            "database_reads_only": True,
            "pending_memory_candidates_are_not_asserted_facts": True,
        },
    }
