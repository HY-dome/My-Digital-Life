import hashlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_mapping_review_service import (
    MhrMappingReviewSubmissionError,
    submit_mapping_review,
)
from app.database import Base
from app.models import (
    LifeRecord,
    MhrMappingReviewEventRecord,
    MhrMappingReviewRecord,
    UserRecord,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([
            UserRecord(
                user_id="owner-user",
                username="owner",
                password_hash="scrypt$fixture",
                is_active=True,
            ),
            UserRecord(
                user_id="other-user",
                username="other",
                password_hash="scrypt$fixture",
                is_active=True,
            ),
        ])
        session.flush()
        session.add(
            LifeRecord(entity_id="life-1", owner_user_id="owner-user")
        )
        session.commit()
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _submit(db_session, **overrides):
    document = '{"schema_version":1,"mappings":[]}'
    values = {
        "entity_id": "life-1",
        "submitter_user_id": "owner-user",
        "model_family": "MHR v1.2.2",
        "mapping_document_json": document,
        "mapping_document_sha256": hashlib.sha256(document.encode()).hexdigest(),
        "source_model_sha256": "a" * 64,
        "source_reference_pose_sha256": "b" * 64,
        "target_rig_sha256": "c" * 64,
        "metadata_revision": "mhr-runtime-metadata-v1",
    }
    values.update(overrides)
    return submit_mapping_review(db_session, **values)


def test_owner_can_submit_pending_mapping_review_with_first_event(db_session):
    review = _submit(db_session)
    db_session.commit()
    assert review.decision == "pending"
    assert review.document_revision == 1
    assert review.submitted_by == "owner-user"
    events = db_session.query(MhrMappingReviewEventRecord).filter_by(
        review_id=review.review_id
    ).all()
    assert len(events) == 1
    assert events[0].event_sequence == 1
    assert events[0].event_type == "submitted"
    assert events[0].actor_user_id == "owner-user"


def test_non_owner_cannot_submit_mapping_review(db_session):
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, submitter_user_id="other-user")


def test_mapping_document_digest_is_recomputed_from_raw_json(db_session):
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, mapping_document_sha256="d" * 64)


def test_mapping_review_requires_valid_json_object(db_session):
    document = "[]"
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(
            db_session,
            mapping_document_json=document,
            mapping_document_sha256=hashlib.sha256(document.encode()).hexdigest(),
        )


def test_asset_digests_must_be_sha256(db_session):
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, source_model_sha256="not-a-digest")


def test_each_submission_creates_a_new_review_revision(db_session):
    first = _submit(db_session)
    db_session.commit()
    second = _submit(db_session)
    db_session.commit()
    assert first.document_revision == 1
    assert second.document_revision == 2
    assert first.review_id != second.review_id
    assert db_session.query(MhrMappingReviewRecord).count() == 2
