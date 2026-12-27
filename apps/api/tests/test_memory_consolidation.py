import app.main  # noqa: F401
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.database import SessionLocal
from app.models import LifeRecord, MemoryRecord, MemoryConsolidationCandidateRecord
from app.ai.memory_consolidation import build_memory_consolidation_candidates


def _add_episode(db, entity_id, memory_id, content, *, archived=False, expires_at=None, confidence=0.9):
    db.add(MemoryRecord(
        memory_id=memory_id,
        entity_id=entity_id,
        memory_type="episodic",
        memory_tier="short_term",
        content=content,
        importance=0.5,
        confidence=confidence,
        source="test_observation",
        expires_at=expires_at,
        is_archived=archived,
    ))


def test_consolidation_requires_repeated_identical_evidence_and_is_entity_scoped():
    with SessionLocal() as db:
        life = LifeRecord(entity_id=str(uuid4()))
        other = LifeRecord(entity_id=str(uuid4()))
        db.add_all([life, other])
        db.flush()
        _add_episode(db, life.entity_id, "episode-a", "The blue door is closed.")
        _add_episode(db, life.entity_id, "episode-b", "  THE BLUE DOOR IS CLOSED.  ", confidence=0.8)
        _add_episode(db, life.entity_id, "episode-c", "A single unsupported observation.")
        _add_episode(db, life.entity_id, "episode-expired", "The blue door is closed.", expires_at=datetime.now(timezone.utc) - timedelta(days=1))
        _add_episode(db, life.entity_id, "episode-archived", "The blue door is closed.", archived=True)
        _add_episode(db, other.entity_id, "foreign-episode", "The blue door is closed.")
        db.commit()

        candidates = build_memory_consolidation_candidates(db, entity_id=life.entity_id)

        assert len(candidates) == 1
        candidate = candidates[0]
        assert candidate.content == "The blue door is closed."
        assert candidate.memory_type == "semantic"
        assert candidate.source_memory_ids == ["episode-a", "episode-b"]
        assert candidate.evidence_count == 2
        assert candidate.confidence == 0.8
        assert candidate.status == "pending"
        assert db.query(MemoryConsolidationCandidateRecord).filter_by(entity_id=other.entity_id).count() == 0


def test_consolidation_is_idempotent_and_never_promotes_memories():
    with SessionLocal() as db:
        life = LifeRecord(entity_id=str(uuid4()))
        db.add(life)
        db.flush()
        _add_episode(db, life.entity_id, "repeat-a", "The room has natural light.")
        _add_episode(db, life.entity_id, "repeat-b", "The room has natural light.")
        db.commit()

        first = build_memory_consolidation_candidates(db, entity_id=life.entity_id)
        second = build_memory_consolidation_candidates(db, entity_id=life.entity_id)

        assert len(first) == 1
        assert second == []
        source_records = db.query(MemoryRecord).filter_by(entity_id=life.entity_id).all()
        assert all(item.memory_tier == "short_term" for item in source_records)
        assert all(item.memory_type == "episodic" for item in source_records)


def test_consolidation_rejects_unsafe_limits_and_missing_entity():
    with SessionLocal() as db:
        for kwargs in ({"entity_id": "missing", "min_support": 2}, {"entity_id": "missing", "min_support": 1}, {"entity_id": "missing", "limit": 101}):
            try:
                build_memory_consolidation_candidates(db, **kwargs)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid consolidation request must fail")
