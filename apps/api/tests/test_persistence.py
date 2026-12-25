from sqlalchemy import select

from app.database import SessionLocal
from app.models import ExecutionEvent, LifeRecord


def test_life_state_and_execution_history_are_persisted():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"}) as client:
        created = client.post("/api/v1/life")
        assert created.status_code == 200
        entity_id = created.json()["entity_id"]

        started = client.post(
            f"/api/v1/life/{entity_id}/commands",
            json={"action": "WALK", "request_id": "persisted-run-1", "parameters": {}},
        )
        assert started.status_code == 200

        running = client.post(
            f"/api/v1/life/{entity_id}/executions/persisted-run-1",
            json={"status": "running", "revision": 1, "detail": "Started"},
        )
        assert running.status_code == 200

    # Read from a fresh SQLAlchemy session to prove the record is not held
    # only in the request handler's process-local state.
    with SessionLocal() as db:
        state = db.scalar(select(LifeRecord).where(LifeRecord.entity_id == entity_id))
        assert state is not None
        assert state.status == "ACTING"
        assert state.execution_status == "running"
        assert state.execution_revision == 1

        events = db.scalars(
            select(ExecutionEvent)
            .where(ExecutionEvent.entity_id == entity_id)
            .order_by(ExecutionEvent.revision)
        ).all()
        assert [(event.revision, event.status) for event in events] == [
            (0, "queued"),
            (1, "running"),
        ]
