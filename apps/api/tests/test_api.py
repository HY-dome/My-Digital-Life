from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_life_starts_with_autonomy_disabled():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    assert response.json()["status"] == "IDLE"
    assert response.json()["autonomy_enabled"] is False


def test_stop_disables_autonomy():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "STOPPED"
    assert response.json()["autonomy_enabled"] is False


def test_unknown_action_is_rejected():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "FLY", "parameters": {}},
    )
    assert response.status_code == 422


def test_stopped_life_cannot_be_resumed_by_pause():
    life = client.post("/api/v1/life").json()
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "PAUSE", "parameters": {}},
    )
    assert response.status_code == 409


def test_reset_returns_stopped_life_to_idle_without_autonomy():
    life = client.post("/api/v1/life").json()
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(f"/api/v1/life/{life['entity_id']}/reset")
    assert response.status_code == 200
    assert response.json()["status"] == "IDLE"
    assert response.json()["autonomy_enabled"] is False


def test_pause_and_resume_life():
    life = client.post("/api/v1/life").json()
    paused = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "PAUSE", "parameters": {}},
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "PAUSED"

    resumed = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "IDLE"


def test_resume_is_rejected_unless_paused():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert response.status_code == 409


def test_stop_cannot_be_resumed_without_reset():
    life = client.post("/api/v1/life").json()
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert response.status_code == 409
