"""Conservative, deterministic memory consolidation with explicit evidence links.

This stage only proposes repeated, identical episodic observations. It never
promotes a candidate into durable memory or treats model-generated text as fact.
"""
import hashlib
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import LifeRecord, MemoryConsolidationCandidateRecord, MemoryRecord


def _canonical_content(content: str) -> str:
    return re.sub(r"\\s+", " ", content).strip().casefold()


def _fingerprint(content: str) -> str:
    return hashlib.sha256(_canonical_content(content).encode("utf-8")).hexdigest()


def build_memory_consolidation_candidates(
    db: Session,
    *,
    entity_id: str,
    min_support: int = 2,
    limit: int = 50,
) -> list[MemoryConsolidationCandidateRecord]:
    """Persist pending candidates only when identical eligible episodes repeat."""
    if min_support < 2 or min_support > 20:
        raise ValueError("min_support must be between 2 and 20")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if db.get(LifeRecord, entity_id) is None:
        raise ValueError("Digital life not found")

    now = datetime.now(timezone.utc)
    records = db.scalars(
        select(MemoryRecord).where(
            MemoryRecord.entity_id == entity_id,
            MemoryRecord.memory_type == "episodic",
            MemoryRecord.is_archived.is_(False),
            (MemoryRecord.expires_at.is_(None)) | (MemoryRecord.expires_at > now),
        ).order_by(MemoryRecord.created_at.asc(), MemoryRecord.memory_id.asc()).limit(500)
    ).all()

    groups: dict[str, list[MemoryRecord]] = {}
    for record in records:
        canonical = _canonical_content(record.content)
        if not canonical:
            continue
        groups.setdefault(_fingerprint(record.content), []).append(record)

    candidates: list[MemoryConsolidationCandidateRecord] = []
    for fingerprint, evidence in sorted(groups.items()):
        if len(evidence) < min_support:
            continue
        existing = db.scalar(select(MemoryConsolidationCandidateRecord).where(
            MemoryConsolidationCandidateRecord.entity_id == entity_id,
            MemoryConsolidationCandidateRecord.fingerprint == fingerprint,
        ))
        if existing is not None:
            continue
        evidence = evidence[:20]
        candidate = MemoryConsolidationCandidateRecord(
            candidate_id=str(uuid4()),
            entity_id=entity_id,
            fingerprint=fingerprint,
            content=evidence[0].content.strip(),
            memory_type="semantic",
            source_memory_ids=[item.memory_id for item in evidence],
            evidence_count=len(evidence),
            confidence=round(min(float(item.confidence) for item in evidence), 6),
            status="pending",
            created_at=now,
        )
        db.add(candidate)
        candidates.append(candidate)
        if len(candidates) >= limit:
            break

    db.commit()
    for candidate in candidates:
        db.refresh(candidate)
    return candidates
