from fastapi.testclient import TestClient

from app.main import app


def test_health_remains_public():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200


def test_api_rejects_missing_and_invalid_bearer_tokens(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "correct-test-secret-with-at-least-32-characters")
    with TestClient(app) as client:
        missing = client.post("/api/v1/life")
        invalid = client.post(
            "/api/v1/life",
            headers={"Authorization": "Bearer wrong-secret"},
        )
    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"


def test_api_fails_closed_when_authentication_secret_is_missing(monkeypatch):
    monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
    with TestClient(app) as client:
        response = client.post("/api/v1/life")
    assert response.status_code == 503
    assert response.json()["detail"] == "API authentication is not configured"


def test_api_accepts_valid_bearer_token(monkeypatch):
    token = "correct-test-secret-with-at-least-32-characters"
    monkeypatch.setenv("API_AUTH_TOKEN", token)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/life",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == 200
    assert response.json()["autonomy_enabled"] is False



def test_example_placeholder_secret_fails_closed_for_api_and_account_auth(monkeypatch):
    placeholder = "replace-with-a-random-secret-at-least-32-characters-long"
    monkeypatch.setenv("API_AUTH_TOKEN", placeholder)
    with TestClient(app) as client:
        protected = client.post("/api/v1/life")
        registration = client.post(
            "/api/v1/auth/register",
            json={
                "bootstrap_token": placeholder,
                "username": "placeholder-secret-user",
                "password": "long-enough-test-password",
            },
        )
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "placeholder-secret-user", "password": "long-enough-test-password"},
        )
    assert protected.status_code == 503
    assert registration.status_code == 503
    assert login.status_code == 503
    assert protected.json()["detail"] == "API authentication is not configured"
