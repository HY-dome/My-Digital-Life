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
