from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base

from app.ai.mhr_review_permissions import (
    MhrReviewPermissionError,
    ensure_independent_reviewer,
    require_active_reviewer_grant,
    resolve_trusted_grantor,
    grant_reviewer_access,
    revoke_reviewer_access,
)
from app.models import MhrReviewerGrantRecord, UserRecord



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
        session.commit()
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _grant(db_session, **overrides):
    values = {
        "grant_id": "grant-permission-test",
        "user_id": "reviewer-user",
        "model_family": "MHR v1.2.2",
        "granted_by": "owner-user",
        "grant_reason": "Permission service fixture",
    }
    values.update(overrides)
    grant = MhrReviewerGrantRecord(**values)
    db_session.add(grant)
    db_session.commit()
    return grant


def test_reviewer_must_have_active_model_scoped_grant(db_session):
    _grant(db_session)
    grant = require_active_reviewer_grant(
        db_session,
        "reviewer-user",
        "MHR v1.2.2",
        now=datetime.now(timezone.utc),
    )
    assert grant.grant_id == "grant-permission-test"


def test_reviewer_grant_does_not_apply_to_another_model_family(db_session):
    _grant(db_session)
    with pytest.raises(MhrReviewPermissionError):
        require_active_reviewer_grant(
            db_session, "reviewer-user", "MHR v9.9.9"
        )


def test_expired_reviewer_grant_is_rejected(db_session):
    _grant(
        db_session,
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    with pytest.raises(MhrReviewPermissionError):
        require_active_reviewer_grant(
            db_session, "reviewer-user", "MHR v1.2.2"
        )


def test_revoked_reviewer_grant_is_rejected(db_session):
    _grant(
        db_session,
        status="revoked",
        revoked_at=datetime.now(timezone.utc),
        revoked_by="owner-user",
    )
    with pytest.raises(MhrReviewPermissionError):
        require_active_reviewer_grant(
            db_session, "reviewer-user", "MHR v1.2.2"
        )


def test_inactive_user_cannot_review_even_with_active_grant(db_session):
    _grant(db_session)
    user = db_session.get(UserRecord, "reviewer-user")
    user.is_active = False
    db_session.commit()
    with pytest.raises(MhrReviewPermissionError):
        require_active_reviewer_grant(
            db_session, "reviewer-user", "MHR v1.2.2"
        )


def test_mapping_submitter_cannot_review_own_mapping():
    with pytest.raises(MhrReviewPermissionError):
        ensure_independent_reviewer("owner-user", "owner-user")


def test_different_reviewer_can_review_mapping():
    ensure_independent_reviewer("owner-user", "reviewer-user")



def test_trusted_grantor_requires_explicit_deployment_identity(
    db_session, monkeypatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.delenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", raising=False)
    with pytest.raises(MhrReviewPermissionError):
        resolve_trusted_grantor(db_session, "x" * 48)


def test_trusted_grantor_binds_admin_token_to_configured_active_user(
    db_session, monkeypatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    grantor = resolve_trusted_grantor(db_session, "x" * 48)
    assert grantor.user_id == "owner-user"


def test_trusted_grantor_rejects_wrong_admin_token(
    db_session, monkeypatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    with pytest.raises(MhrReviewPermissionError):
        resolve_trusted_grantor(db_session, "y" * 48)



def test_trusted_grantor_can_grant_scoped_reviewer_access(db_session, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    grant = grant_reviewer_access(
        db_session,
        "x" * 48,
        "reviewer-user",
        "MHR v1.2.2",
        "Approved reviewer onboarding",
    )
    db_session.commit()
    assert grant.user_id == "reviewer-user"
    assert grant.granted_by == "owner-user"
    assert grant.status == "active"
    assert require_active_reviewer_grant(
        db_session, "reviewer-user", "MHR v1.2.2"
    ).grant_id == grant.grant_id


def test_duplicate_active_reviewer_grant_is_rejected(db_session, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    grant_reviewer_access(
        db_session, "x" * 48, "reviewer-user", "MHR v1.2.2", "First grant"
    )
    db_session.commit()
    with pytest.raises(MhrReviewPermissionError):
        grant_reviewer_access(
            db_session, "x" * 48, "reviewer-user", "MHR v1.2.2", "Duplicate"
        )


def test_trusted_grantor_can_revoke_without_overwriting_grant_reason(
    db_session, monkeypatch
):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    grant = grant_reviewer_access(
        db_session, "x" * 48, "reviewer-user", "MHR v1.2.2", "Original grant"
    )
    db_session.commit()
    revoked = revoke_reviewer_access(
        db_session, "x" * 48, grant.grant_id, "Reviewer role ended"
    )
    db_session.commit()
    assert revoked.status == "revoked"
    assert revoked.revoked_by == "owner-user"
    assert revoked.revocation_reason == "Reviewer role ended"
    assert revoked.grant_reason == "Original grant"
    with pytest.raises(MhrReviewPermissionError):
        require_active_reviewer_grant(
            db_session, "reviewer-user", "MHR v1.2.2"
        )



def test_trusted_grantor_cannot_grant_reviewer_role_to_self(db_session, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "x" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    with pytest.raises(MhrReviewPermissionError):
        grant_reviewer_access(
            db_session,
            "x" * 48,
            "owner-user",
            "MHR v1.2.2",
            "Self grant must be rejected",
        )
