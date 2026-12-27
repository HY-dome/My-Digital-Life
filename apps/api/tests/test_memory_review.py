import app.main  # noqa: F401
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.database import SessionLocal
from app.models import LifeRecord, MemoryCandidateDecisionRecord, MemoryConsolidationCandidateRecord, MemoryRecord, UserRecord
from app.ai.memory_consolidation import _fingerprint
from app.ai.memory_review import MemoryReviewError, review_memory_candidate


def _fixture(db, *, expired=False):
    owner_id = str(uuid4())
    entity_id = str(uuid4())
    candidate_id = str(uuid4())
    db.add_all([
        UserRecord(user_id=owner_id, username="review-" + owner_id.replace("-", "")[:20], password_hash="scrypt$test$test", is_active=True),
        LifeRecord(entity_id=entity_id, owner_user_id=owner_id),
    ])
    db.flush()
    content = "The blue door is closed."
    source_ids = [str(uuid4()), str(uuid4())]
    expiry = datetime.now(timezone.utc) - timedelta(days=1) if expired else None
    for source_id in source_ids:
        db.add(MemoryRecord(
            memory_id=source_id, entity_id=entity_id, memory_type="episodic",
            memory_tier="short_term", content=content, importance=0.6,
            confidence=0.9, source="simulation_observation", expires_at=expiry,
            context={}, is_archived=False,
        ))
    db.add(MemoryConsolidationCandidateRecord(
        candidate_id=candidate_id, entity_id=entity_id,
        fingerprint=_fingerprint(content), content=content, memory_type="semantic",
        source_memory_ids=source_ids, evidence_count=2, confidence=0.9, status="pending",
    ))
    db.commit()
    return owner_id, candidate_id, entity_id, source_ids


def test_owner_approval_promotes_with_full_provenance_and_decision_record():
    with SessionLocal() as db:
        owner, candidate_id, entity_id, source_ids = _fixture(db)
        event = review_memory_candidate(db, candidate_id=candidate_id, reviewer_id=owner, decision="approved", note="Evidence checked.")
        assert event.decision == "approved"
        assert event.source_memory_ids == source_ids
        promoted = db.query(MemoryRecord).filter_by(entity_id=entity_id, source="approved_memory_consolidation").one()
        assert promoted.memory_type == "semantic"
        assert promoted.memory_tier == "long_term"
        assert promoted.context["source_memory_ids"] == source_ids
        assert promoted.context["decision_id"] == event.decision_id
        assert db.query(MemoryCandidateDecisionRecord).filter_by(candidate_id=candidate_id).count() == 1


def test_non_owner_cannot_review_candidate():
    with SessionLocal() as db:
        owner, candidate_id, _, _ = _fixture(db)
        outsider = str(uuid4())
        db.add(UserRecord(user_id=outsider, username="outsider-" + outsider.replace("-", "")[:20], password_hash="scrypt$test$test", is_active=True))
        db.commit()
        with pytest.raises(MemoryReviewError, match="owning account"):
            review_memory_candidate(db, candidate_id=candidate_id, reviewer_id=outsider, decision="approved")
        db.rollback()


def test_rejection_records_decision_without_promoting_memory():
    with SessionLocal() as db:
        owner, candidate_id, entity_id, _ = _fixture(db)
        event = review_memory_candidate(db, candidate_id=candidate_id, reviewer_id=owner, decision="rejected", note="Insufficient evidence.")
        assert event.decision == "rejected"
        assert db.query(MemoryRecord).filter_by(entity_id=entity_id, source="approved_memory_consolidation").count() == 0


def test_review_refuses_expired_source_without_recording_decision():
    with SessionLocal() as db:
        owner, candidate_id, _, _ = _fixture(db, expired=True)
        with pytest.raises(MemoryReviewError, match="expired"):
            review_memory_candidate(db, candidate_id=candidate_id, reviewer_id=owner, decision="approved")
        db.rollback()
        assert db.query(MemoryCandidateDecisionRecord).filter_by(candidate_id=candidate_id).count() == 0


def test_candidate_can_only_receive_one_decision():
    with SessionLocal() as db:
        owner, candidate_id, _, _ = _fixture(db)
        review_memory_candidate(db, candidate_id=candidate_id, reviewer_id=owner, decision="rejected")
        with pytest.raises(MemoryReviewError, match="already been reviewed"):
            review_memory_candidate(db, candidate_id=candidate_id, reviewer_id=owner, decision="approved")
        db.rollback()
        assert db.query(MemoryCandidateDecisionRecord).filter_by(candidate_id=candidate_id).count() == 1
