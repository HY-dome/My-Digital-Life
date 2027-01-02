import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    LifeRecord,
    MhrMappingReviewEventRecord,
    MhrMappingReviewRecord,
    MhrReviewerGrantRecord,
    UserRecord,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    with session_factory() as session:
        reviewer = UserRecord(
            user_id="reviewer-user",
            username="reviewer",
            password_hash="scrypt$fixture",
            is_active=True,
        )
        owner = UserRecord(
            user_id="owner-user",
            username="owner",
            password_hash="scrypt$fixture",
            is_active=True,
        )
        session.add_all([reviewer, owner])
        session.flush()
        session.add(LifeRecord(entity_id="life-1", owner_user_id=owner.user_id))
        session.commit()
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _review():
    return MhrMappingReviewRecord(
        review_id="review-1",
        entity_id="life-1",
        model_family="MHR v1.2.2",
        document_revision=1,
        mapping_document_json='{"schema_version":1}',
        mapping_document_sha256="a" * 64,
        source_model_sha256="b" * 64,
        source_reference_pose_sha256="c" * 64,
        target_rig_sha256="d" * 64,
        metadata_revision="runtime-metadata-v1",
        submitted_by="owner-user",
    )


def test_mhr_reviewer_grant_is_scoped_to_model_family(db_session):
    grant = MhrReviewerGrantRecord(
        grant_id="grant-1",
        user_id="reviewer-user",
        model_family="MHR v1.2.2",
        granted_by="owner-user",
        grant_reason="Fixture grant for persistence contract test",
    )
    db_session.add(grant)
    db_session.commit()

    stored = db_session.get(MhrReviewerGrantRecord, "grant-1")
    assert stored.status == "active"
    assert stored.model_family == "MHR v1.2.2"
    assert stored.user_id == "reviewer-user"


def test_mapping_review_version_and_events_are_separately_persisted(db_session):
    review = _review()
    db_session.add(review)
    db_session.flush()
    db_session.add(
        MhrMappingReviewEventRecord(
            event_id="event-1",
            review_id=review.review_id,
            event_sequence=1,
            event_type="submitted",
            actor_user_id="owner-user",
            note="Mapping submitted for independent review",
        )
    )
    db_session.add(
        MhrMappingReviewEventRecord(
            event_id="event-2",
            review_id=review.review_id,
            event_sequence=2,
            event_type="approved",
            actor_user_id="reviewer-user",
            note="Fixture event only; not a real mapping approval",
        )
    )
    db_session.commit()

    stored = db_session.get(MhrMappingReviewRecord, "review-1")
    events = (
        db_session.query(MhrMappingReviewEventRecord)
        .filter_by(review_id="review-1")
        .order_by(MhrMappingReviewEventRecord.event_sequence)
        .all()
    )
    assert stored.decision == "pending"
    assert stored.mapping_document_sha256 == "a" * 64
    assert stored.source_model_sha256 == "b" * 64
    assert [event.event_type for event in events] == ["submitted", "approved"]
    assert [event.event_sequence for event in events] == [1, 2]


def test_mapping_review_revision_cannot_be_reused(db_session):
    db_session.add(_review())
    db_session.commit()
    duplicate = _review()
    duplicate.review_id = "review-duplicate"
    with pytest.raises(IntegrityError):
        db_session.add(duplicate)
        db_session.commit()
    db_session.rollback()


def test_mapping_review_event_sequence_cannot_be_reused(db_session):
    review = _review()
    db_session.add(review)
    db_session.flush()
    db_session.add(
        MhrMappingReviewEventRecord(
            event_id="event-first",
            review_id=review.review_id,
            event_sequence=1,
            event_type="submitted",
            actor_user_id="owner-user",
        )
    )
    db_session.commit()

    with pytest.raises(IntegrityError):
        db_session.add(
            MhrMappingReviewEventRecord(
                event_id="event-duplicate",
                review_id=review.review_id,
                event_sequence=1,
                event_type="rejected",
                actor_user_id="reviewer-user",
            )
        )
        db_session.commit()
    db_session.rollback()


def test_mapping_review_rejects_malformed_digest_lengths(db_session):
    invalid = _review()
    invalid.mapping_document_sha256 = "not-a-sha"
    with pytest.raises(IntegrityError):
        db_session.add(invalid)
        db_session.commit()
    db_session.rollback()


def test_mapping_review_rejects_unknown_decision(db_session):
    invalid = _review()
    invalid.decision = "self_approved"
    with pytest.raises(IntegrityError):
        db_session.add(invalid)
        db_session.commit()
    db_session.rollback()


def test_mapping_review_defaults_to_pending_before_any_human_decision(db_session):
    review = _review()
    db_session.add(review)
    db_session.commit()
    stored = db_session.get(MhrMappingReviewRecord, review.review_id)
    assert stored.decision == "pending"
