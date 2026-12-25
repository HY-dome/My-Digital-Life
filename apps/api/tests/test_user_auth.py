import json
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


def _mhr_registry_document(model_family="MHR test family"):
    def frame(time_ms):
        return {
            "timeMs": time_ms,
            "identityCoeffs": [0.0] * 45,
            "modelParameters": [0.0] * 204,
            "faceExpressionCoeffs": [0.0] * 72,
        }
    return json.dumps({
        "format": "mhr-action-registry",
        "version": 1,
        "modelFamily": model_family,
        "bindings": {
            "WAVE": {
                "action": "WAVE",
                "clipId": "test-wave-clip",
                "modelFamily": model_family,
                "source": "runtime-capture",
                "loop": "once",
                "returnToIdle": False,
                "semanticReview": {
                    "status": "human-reviewed",
                    "reviewer": "test reviewer",
                    "reviewedAt": "2026-12-26T00:00:00Z",
                    "notes": "Test fixture only; not a semantic validation claim.",
                },
                "clip": {
                    "version": 1,
                    "durationMs": 1000,
                    "keyframes": [frame(0), frame(1000)],
                },
            }
        },
    })


def test_mhr_registry_is_owner_scoped_and_uses_optimistic_revisions(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "mhr-registry-owner"
    assert register(username).status_code == 200
    token = login(username).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post("/api/v1/life", headers=headers)
    assert created.status_code == 200
    entity_id = created.json()["entity_id"]

    saved = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": _mhr_registry_document(), "expected_revision": 0},
    )
    assert saved.status_code == 200
    assert saved.json()["revision"] == 1
    assert saved.json()["document_saved"] is True
    assert saved.json()["executable_content_stored"] is False

    loaded = client.get(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        params={"model_family": "MHR test family"},
    )
    assert loaded.status_code == 200
    assert loaded.json()["document"] == _mhr_registry_document()
    assert loaded.json()["revision"] == 1

    stale = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": _mhr_registry_document(), "expected_revision": 0},
    )
    assert stale.status_code == 409

    updated = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": _mhr_registry_document(), "expected_revision": 1},
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2


def test_mhr_registry_rejects_admin_and_foreign_account_access(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "mhr-registry-private-owner"
    assert register(username).status_code == 200
    owner_headers = {"Authorization": f"Bearer {login(username).json()['access_token']}"}
    entity_id = client.post("/api/v1/life", headers=owner_headers).json()["entity_id"]

    admin_write = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers={"Authorization": f"Bearer {BOOTSTRAP}"},
        json={"document": _mhr_registry_document(), "expected_revision": 0},
    )
    assert admin_write.status_code == 403

    foreign_username = "mhr-registry-foreign-user"
    assert register(foreign_username).status_code == 200
    foreign_headers = {"Authorization": f"Bearer {login(foreign_username).json()['access_token']}"}
    foreign_read = client.get(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=foreign_headers,
        params={"model_family": "MHR test family"},
    )
    assert foreign_read.status_code == 404


def test_mhr_registry_rejects_malformed_or_oversized_motion_documents(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "mhr-registry-invalid-owner"
    assert register(username).status_code == 200
    headers = {"Authorization": f"Bearer {login(username).json()['access_token']}"}
    entity_id = client.post("/api/v1/life", headers=headers).json()["entity_id"]

    malformed = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": "{", "expected_revision": 0},
    )
    assert malformed.status_code == 422

    invalid = json.loads(_mhr_registry_document())
    invalid["bindings"]["WAVE"]["clip"]["keyframes"][0]["modelParameters"] = [0.0]
    rejected = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": json.dumps(invalid), "expected_revision": 0},
    )
    assert rejected.status_code == 422

    oversized_number = json.loads(_mhr_registry_document())
    oversized_number["bindings"]["WAVE"]["clip"]["keyframes"][0]["timeMs"] = 10 ** 10000
    huge = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": json.dumps(oversized_number), "expected_revision": 0},
    )
    assert huge.status_code == 422

    unexpected_field = json.loads(_mhr_registry_document())
    unexpected_field["bindings"]["WAVE"]["clip"]["executable"] = "not allowed"
    extra = client.put(
        f"/api/v1/life/{entity_id}/action-registries",
        headers=headers,
        json={"document": json.dumps(unexpected_field), "expected_revision": 0},
    )
    assert extra.status_code == 422
