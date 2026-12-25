from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"})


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


def test_execution_events_sync_life_status_and_are_idempotent():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-001"
    started = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WALK", "request_id": request_id, "parameters": {}},
    )
    assert started.status_code == 200
    assert started.json()["execution_status"] == "queued"
    assert started.json()["status"] == "ACTING"

    running = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "running", "revision": 1},
    )
    assert running.status_code == 200
    assert running.json()["execution_status"] == "running"

    completed = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "completed", "revision": 2},
    )
    assert completed.status_code == 200
    assert completed.json()["execution_status"] == "completed"
    assert completed.json()["status"] == "IDLE"

    replay = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "completed", "revision": 2},
    )
    assert replay.status_code == 200
    assert replay.json()["execution_revision"] == 2


def test_execution_update_rejects_stale_request_and_revision_gap():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-002"
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WAVE", "request_id": request_id, "parameters": {}},
    )
    gap = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "completed", "revision": 2},
    )
    assert gap.status_code == 409

    stale = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/another-request",
        json={"status": "running", "revision": 1},
    )
    assert stale.status_code == 409


def test_stopped_life_remains_stopped_after_late_execution_event():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-003"
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WAVE", "request_id": request_id, "parameters": {}},
    )
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "cancelled", "revision": 1, "detail": "Emergency stop"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "STOPPED"


def test_reset_invalidates_previous_execution_events():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-reset"
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WALK", "request_id": request_id, "parameters": {}},
    )
    reset = client.post(f"/api/v1/life/{life['entity_id']}/reset")
    assert reset.status_code == 200
    assert reset.json()["execution_id"] is None
    assert reset.json()["execution_status"] == "idle"
    stale = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "running", "revision": 1},
    )
    assert stale.status_code == 409


def test_new_action_is_rejected_while_execution_is_active():
    life = client.post("/api/v1/life").json()
    first = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WALK", "request_id": "active-run-1", "parameters": {}},
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WAVE", "request_id": "active-run-2", "parameters": {}},
    )
    assert second.status_code == 409
