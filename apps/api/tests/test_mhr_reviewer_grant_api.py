from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.database import Base
from app.models import UserRecord


def _client_and_database(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        db.add_all([
            UserRecord(
                user_id="owner-user",
                username="owner",
                password_hash="scrypt$fixture",
                is_active=True,
            ),
            UserRecord(
                user_id="reviewer-user",
                username="reviewer",
                password_hash="scrypt$fixture",
                is_active=True,
            ),
        ])
        db.commit()
    monkeypatch.setattr(main, "SessionLocal", factory)
    monkeypatch.setenv("API_AUTH_TOKEN", "z" * 48)
    monkeypatch.setenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", "owner-user")
    return TestClient(main.app), factory, engine


def test_reviewer_grant_api_requires_admin_bearer(monkeypatch):
    client, factory, engine = _client_and_database(monkeypatch)
    try:
        response = client.post(
            "/api/v1/admin/mhr/reviewer-grants",
            json={
                "reviewer_user_id": "reviewer-user",
                "model_family": "MHR v1.2.2",
                "grant_reason": "Verified reviewer",
            },
        )
        assert response.status_code == 401
    finally:
        engine.dispose()


def test_reviewer_grant_api_creates_and_revokes_a_scoped_grant(monkeypatch):
    client, factory, engine = _client_and_database(monkeypatch)
    headers = {"Authorization": "Bearer " + "z" * 48}
    try:
        created = client.post(
            "/api/v1/admin/mhr/reviewer-grants",
            headers=headers,
            json={
                "reviewer_user_id": "reviewer-user",
                "model_family": "MHR v1.2.2",
                "grant_reason": "Verified reviewer",
            },
        )
        assert created.status_code == 201, created.text
        grant = created.json()
        assert grant["user_id"] == "reviewer-user"
        assert grant["granted_by"] == "owner-user"
        assert grant["status"] == "active"

        revoked = client.post(
            f"/api/v1/admin/mhr/reviewer-grants/{grant['grant_id']}/revoke",
            headers=headers,
            json={"revoke_reason": "Reviewer assignment ended"},
        )
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["status"] == "revoked"
        assert revoked.json()["revocation_reason"] == "Reviewer assignment ended"
        assert revoked.json()["grant_reason"] == "Verified reviewer"
    finally:
        engine.dispose()


def test_reviewer_grant_api_fails_closed_without_trusted_grantor(monkeypatch):
    client, factory, engine = _client_and_database(monkeypatch)
    monkeypatch.delenv("MHR_REVIEW_GRANT_ADMIN_USER_ID", raising=False)
    headers = {"Authorization": "Bearer " + "z" * 48}
    try:
        response = client.post(
            "/api/v1/admin/mhr/reviewer-grants",
            headers=headers,
            json={
                "reviewer_user_id": "reviewer-user",
                "model_family": "MHR v1.2.2",
                "grant_reason": "Verified reviewer",
            },
        )
        assert response.status_code == 403
    finally:
        engine.dispose()
