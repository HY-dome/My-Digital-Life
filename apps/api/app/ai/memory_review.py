"""由实体所有者授权、并经过来源校验的记忆候选审核。"""
import hashlib
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import LifeRecord, MemoryCandidateDecisionRecord, MemoryConsolidationCandidateRecord, MemoryRecord, UserRecord


class MemoryReviewError(ValueError):
    """当记忆候选无法通过安全审核流程时抛出。"""


def _canonical_content(content: str) -> str:
    return re.sub(r"\s+", " ", content).strip().casefold()


def _fingerprint(content: str) -> str:
    return hashlib.sha256(_canonical_content(content).encode("utf-8")).hexdigest()


def review_memory_candidate(
    db: Session,
    *,
    candidate_id: str,
    reviewer_id: str,
    decision: str,
    note: str = "",
) -> MemoryCandidateDecisionRecord:
    """记录一次性的所有者审核决定，并且只晋升经过核验的证据。"""
    if not isinstance(decision, str) or decision not in {"approved", "rejected"}:
        raise MemoryReviewError("Decision must be approved or rejected")
    if not isinstance(reviewer_id, str) or not reviewer_id or len(reviewer_id) > 36:
        raise MemoryReviewError("A valid account reviewer is required")
    if not isinstance(note, str) or len(note) > 2000:
        raise MemoryReviewError("Review note cannot exceed 2000 characters")

    candidate = db.scalar(
        select(MemoryConsolidationCandidateRecord)
        .where(MemoryConsolidationCandidateRecord.candidate_id == candidate_id)
        .with_for_update()
    )
    if candidate is None:
        raise MemoryReviewError("Memory candidate not found")

    life = db.get(LifeRecord, candidate.entity_id)
    reviewer = db.get(UserRecord, reviewer_id)
    if life is None or reviewer is None or not reviewer.is_active:
        raise MemoryReviewError("Reviewer or life entity is unavailable")
    if life.owner_user_id != reviewer_id:
        raise MemoryReviewError("Only the owning account may review this candidate")
    if candidate.status != "pending":
        raise MemoryReviewError("Memory candidate has already been reviewed")

    existing = db.scalar(select(MemoryCandidateDecisionRecord).where(
        MemoryCandidateDecisionRecord.candidate_id == candidate_id
    ))
    if existing is not None:
        raise MemoryReviewError("A decision already exists for this candidate")

    source_ids = candidate.source_memory_ids
    if (
        not isinstance(source_ids, list)
        or len(source_ids) < 2
        or len(source_ids) > 20
        or any(not isinstance(item, str) for item in source_ids)
        or len(source_ids) != len(set(source_ids))
        or candidate.evidence_count != len(source_ids)
    ):
        raise MemoryReviewError("Candidate source references are invalid")

    sources = db.scalars(select(MemoryRecord).where(
        MemoryRecord.entity_id == candidate.entity_id,
        MemoryRecord.memory_id.in_(source_ids),
    )).all()
    source_by_id = {item.memory_id: item for item in sources}
    if len(source_by_id) != len(source_ids):
        raise MemoryReviewError("One or more source memories no longer exist")

    now = datetime.now(timezone.utc)
    for source in sources:
        if source.memory_type != "episodic" or source.is_archived:
            raise MemoryReviewError("Source evidence is no longer eligible")
        if source.expires_at is not None:
            # SQLite may return timezone-aware columns as naive datetimes.
            # Treat persisted naive values as UTC before comparing with now.
            expires_at = source.expires_at
            if expires_at.tzinfo is None or expires_at.utcoffset() is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= now:
                raise MemoryReviewError("Source evidence has expired")
        if _fingerprint(source.content) != candidate.fingerprint:
            raise MemoryReviewError("Source evidence no longer matches the candidate")
    if _fingerprint(candidate.content) != candidate.fingerprint:
        raise MemoryReviewError("Candidate content fingerprint is invalid")

    decision_id = str(uuid4())
    event = MemoryCandidateDecisionRecord(
        decision_id=decision_id,
        candidate_id=candidate.candidate_id,
        entity_id=candidate.entity_id,
        reviewer_id=reviewer_id,
        decision=decision,
        note=note.strip(),
        source_memory_ids=list(source_ids),
        created_at=now,
    )
    db.add(event)

    if decision == "approved":
        db.add(MemoryRecord(
            memory_id=str(uuid4()),
            entity_id=candidate.entity_id,
            memory_type="semantic",
            memory_tier="long_term",
            content=candidate.content,
            importance=min(float(item.importance) for item in sources),
            confidence=float(candidate.confidence),
            source="approved_memory_consolidation",
            occurred_at=None,
            expires_at=None,
            context={
                "consolidation_candidate_id": candidate.candidate_id,
                "decision_id": decision_id,
                "source_memory_ids": list(source_ids),
                "evidence_count": len(source_ids),
                "reviewer_id": reviewer_id,
            },
            is_archived=False,
            recall_count=0,
        ))

    candidate.status = decision
    db.commit()
    db.refresh(event)
    return event
