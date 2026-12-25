from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
BOOTSTRAP = "bootstrap-secret-for-tests-at-least-32-characters"
PASSWORD = "long-enough-password-for-test"
def register(username):
    return client.post("/api/v1/auth/register", json={"bootstrap_token": BOOTSTRAP, "username": username, "password": PASSWORD})
def login(username):
    return client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
def test_registration_requires_bootstrap_secret(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    response = client.post("/api/v1/auth/register", json={"bootstrap_token": "wrong-bootstrap-secret-at-least-32", "username": "bad-register", "password": PASSWORD})
    assert response.status_code == 403
def test_login_issues_signed_access_token(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "auth-login-test"
    assert register(username).status_code == 200
    response = login(username)
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert len(response.json()["access_token"].split(".")) == 3
def test_life_entities_are_isolated_between_users(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    assert register("ownership-user-a").status_code == 200
    assert register("ownership-user-b").status_code == 200
    token_a = login("ownership-user-a").json()["access_token"]
    token_b = login("ownership-user-b").json()["access_token"]
    created = client.post("/api/v1/life", headers={"Authorization": f"Bearer {token_a}"})
    assert created.status_code == 200
    entity_id = created.json()["entity_id"]
    own = client.get(f"/api/v1/life/{entity_id}", headers={"Authorization": f"Bearer {token_a}"})
    foreign = client.get(f"/api/v1/life/{entity_id}", headers={"Authorization": f"Bearer {token_b}"})
    assert own.status_code == 200
    assert foreign.status_code == 404
def test_invalid_account_token_is_rejected(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.signed.token"})
    assert response.status_code == 401


def test_account_password_is_stored_as_scrypt_hash(monkeypatch):
    from app.database import SessionLocal
    from app.models import UserRecord

    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "password-hash-test"
    assert register(username).status_code == 200
    with SessionLocal() as db:
        user = db.query(UserRecord).filter_by(username=username).one()
        assert user.password_hash.startswith("scrypt$")
        assert PASSWORD not in user.password_hash


def test_expired_and_tampered_tokens_are_rejected(monkeypatch):
    from app.ai.auth import create_access_token, verify_access_token

    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    expired, _, _ = create_access_token("expired-user", lifetime_seconds=-1)
    assert verify_access_token(expired) is None
    assert verify_access_token(expired + "tampered") is None


def test_other_user_cannot_mutate_an_owned_life(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    assert register("ownership-mutate-a").status_code == 200
    assert register("ownership-mutate-b").status_code == 200
    token_a = login("ownership-mutate-a").json()["access_token"]
    token_b = login("ownership-mutate-b").json()["access_token"]
    created = client.post("/api/v1/life", headers={"Authorization": f"Bearer {token_a}"})
    entity_id = created.json()["entity_id"]
    foreign_reset = client.post(
        f"/api/v1/life/{entity_id}/reset",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert foreign_reset.status_code == 404


def test_logout_revokes_session_immediately(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "session-revoke-test"
    assert register(username).status_code == 200
    token = login(username).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    before = client.get("/api/v1/auth/me", headers=headers)
    assert before.status_code == 200
    logged_out = client.post("/api/v1/auth/logout", headers=headers)
    assert logged_out.status_code == 200
    after = client.get("/api/v1/auth/me", headers=headers)
    assert after.status_code == 401
