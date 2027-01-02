from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def test_memory_create_search_recall_and_archive():
    entity_id = create_life()
    created = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "episodic",
            "memory_tier": "long_term",
            "content": "The character explored the northern forest and found a river.",
            "importance": 0.9,
            "confidence": 0.95,
            "source": "simulation_event",
            "context": {"region": "north", "weather": "rain"},
        },
    )
    assert created.status_code == 200
    memory = created.json()
    assert memory["recall_count"] == 0
    assert memory["source"] == "user_submitted"
    assert memory["confidence"] == 0.5
    assert memory["context"]["claimed_source"] == "simulation_event"
    assert memory["context"]["evidence_status"] == "user_asserted_unverified"
    assert memory["context"]["reporter"] == "authenticated_api_client"
    memory_id = memory["memory_id"]

    found = client.get(
        f"/api/v1/life/{entity_id}/memories",
        params={"memory_type": "episodic", "query": "northern forest"},
    )
    assert found.status_code == 200
    assert len(found.json()) == 1
    assert found.json()[0]["memory_id"] == memory_id

    recalled = client.post(
        f"/api/v1/life/{entity_id}/memories/{memory_id}/recall"
    )
    assert recalled.status_code == 200
    assert recalled.json()["recall_count"] == 1
    assert recalled.json()["last_recalled_at"] is not None

    archived = client.post(
        f"/api/v1/life/{entity_id}/memories/{memory_id}/archive"
    )
    assert archived.status_code == 200
    assert archived.json()["is_archived"] is True

    hidden = client.get(f"/api/v1/life/{entity_id}/memories")
    assert hidden.status_code == 200
    assert hidden.json() == []

    included = client.get(
        f"/api/v1/life/{entity_id}/memories",
        params={"include_archived": "true"},
    )
    assert len(included.json()) == 1


def test_memory_requires_existing_life_and_rejects_invalid_expiry():
    missing = client.post(
        "/api/v1/life/not-a-real-life/memories",
        json={"memory_type": "episodic", "content": "orphan memory"},
    )
    assert missing.status_code == 404

    entity_id = create_life()
    invalid = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "semantic",
            "content": "invalid time range",
            "occurred_at": "2026-12-25T12:00:00Z",
            "expires_at": "2026-12-24T12:00:00Z",
        },
    )
    assert invalid.status_code == 422


def test_expired_memories_are_hidden_and_naive_timestamps_are_rejected():
    entity_id = create_life()
    expired = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "episodic",
            "memory_tier": "short_term",
            "content": "This short-term memory has expired.",
            "occurred_at": "2026-12-20T10:00:00Z",
            "expires_at": "2026-12-21T10:00:00Z",
        },
    )
    assert expired.status_code == 200

    visible = client.get(f"/api/v1/life/{entity_id}/memories")
    assert visible.status_code == 200
    assert visible.json() == []

    naive = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "semantic",
            "content": "A timestamp without timezone must be rejected.",
            "occurred_at": "2026-12-25T10:00:00",
        },
    )
    assert naive.status_code == 422


def test_archived_memory_cannot_be_recalled():
    entity_id = create_life()
    memory = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={"memory_type": "semantic", "content": "An archived fact."},
    ).json()
    archived = client.post(
        f"/api/v1/life/{entity_id}/memories/{memory['memory_id']}/archive"
    )
    assert archived.status_code == 200

    recalled = client.post(
        f"/api/v1/life/{entity_id}/memories/{memory['memory_id']}/recall"
    )
    assert recalled.status_code == 409


def test_client_reported_completed_action_creates_unverified_short_term_memory():
    entity_id = create_life()
    started = client.post(
        f"/api/v1/life/{entity_id}/commands",
        json={"action": "WALK", "request_id": "memory-from-action-1", "parameters": {}},
    )
    assert started.status_code == 200

    completed = client.post(
        f"/api/v1/life/{entity_id}/executions/memory-from-action-1",
        json={"status": "running", "revision": 1},
    )
    assert completed.status_code == 200
    completed = client.post(
        f"/api/v1/life/{entity_id}/executions/memory-from-action-1",
        json={"status": "completed", "revision": 2, "detail": "Reached the river."},
    )
    assert completed.status_code == 200

    memories = client.get(
        f"/api/v1/life/{entity_id}/memories",
        params={"memory_type": "episodic", "memory_tier": "short_term"},
    )
    assert memories.status_code == 200
    assert len(memories.json()) == 1
    memory = memories.json()[0]
    assert memory["source"] == "client_reported_action_execution"
    assert memory["content"] == "客户端报告动作 WALK 状态为 completed，尚未经过独立验证。"
    assert memory["confidence"] == 0.35
    assert memory["context"]["status"] == "completed"
    assert memory["context"]["reported_status"] == "completed"
    assert memory["context"]["verification_status"] == "not_verified"
    assert memory["context"]["reporter"] == "authenticated_client"
    assert memory["context"]["detail"] == "Reached the river."
    assert memory["expires_at"] is not None
