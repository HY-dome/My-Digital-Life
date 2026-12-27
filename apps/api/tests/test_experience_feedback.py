import pytest
from fastapi.testclient import TestClient

from app.ai.experience_feedback import ExperienceFeedbackError, apply_simulated_experience
from app.database import SessionLocal
from app.main import app
from app.models import DriveEventRecord, DriveStateRecord, ExperienceFeedbackRecord, GoalRecord


client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def evidence(*ids):
    return {
        "simulation_id": "sandbox-run-001",
        "observation_ids": list(ids) or ["observation-001"],
    }


def test_rest_event_changes_drives_and_writes_auditable_feedback():
    entity_id = create_life()
    with SessionLocal() as db:
        result = apply_simulated_experience(
            db,
            entity_id=entity_id,
            external_event_id="sim-event-rest-001",
            event_type="rest_completed",
            evidence=evidence("obs-rest"),
        )
        drives = db.get(DriveStateRecord, entity_id)
        event = db.query(DriveEventRecord).filter_by(entity_id=entity_id).one()
        audit = db.query(ExperienceFeedbackRecord).filter_by(entity_id=entity_id).one()

    assert result["duplicate"] is False
    assert result["source"] == "simulation"
    assert result["drive_before"]["energy_need"] == 0.2
    assert result["drive_after"]["energy_need"] == pytest.approx(0.02)
    assert result["drive_after"]["comfort_need"] == pytest.approx(0.09)
    assert drives.revision == 1
    assert event.source == "simulation"
    assert event.changes["energy_need"] == pytest.approx(-0.18)
    assert audit.evidence["observation_ids"] == ["obs-rest"]


def test_feedback_replay_is_idempotent_and_event_id_payload_is_immutable():
    entity_id = create_life()
    with SessionLocal() as db:
        first = apply_simulated_experience(
            db, entity_id=entity_id, external_event_id="same-event",
            event_type="learning_completed", evidence=evidence("obs-learning"),
        )
        second = apply_simulated_experience(
            db, entity_id=entity_id, external_event_id="same-event",
            event_type="learning_completed", evidence=evidence("obs-learning"),
        )
        assert first["feedback_id"] == second["feedback_id"]
        assert second["duplicate"] is True
        drives = db.get(DriveStateRecord, entity_id)
        assert drives.revision == 1
        with pytest.raises(ExperienceFeedbackError, match="different event"):
            apply_simulated_experience(
                db, entity_id=entity_id, external_event_id="same-event",
                event_type="hazard_detected", evidence=evidence("obs-learning"),
            )


def test_goal_step_requires_active_goal_and_caps_each_progress_increment():
    entity_id = create_life()
    goal_response = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Learn the room", "category": "learning", "priority": 0.7},
    )
    assert goal_response.status_code == 200
    goal_id = goal_response.json()["goal_id"]
    activate = client.patch(
        f"/api/v1/life/{entity_id}/goals/{goal_id}",
        json={"status": "active"},
    )
    assert activate.status_code == 200

    with SessionLocal() as db:
        with pytest.raises(ExperienceFeedbackError, match="at most 0.25"):
            apply_simulated_experience(
                db, entity_id=entity_id, external_event_id="too-much",
                event_type="goal_step_completed", evidence=evidence("obs-too-much"),
                goal_id=goal_id, progress_delta=0.5,
            )
        for index in range(4):
            result = apply_simulated_experience(
                db, entity_id=entity_id, external_event_id=f"goal-step-{index}",
                event_type="goal_step_completed", evidence=evidence(f"obs-step-{index}"),
                goal_id=goal_id, progress_delta=0.25,
            )
        replay = apply_simulated_experience(
            db, entity_id=entity_id, external_event_id="goal-step-3",
            event_type="goal_step_completed", evidence=evidence("obs-step-3"),
            goal_id=goal_id, progress_delta=0.25,
        )
        assert replay["duplicate"] is True
        with pytest.raises(ExperienceFeedbackError, match="different event"):
            apply_simulated_experience(
                db, entity_id=entity_id, external_event_id="goal-step-3",
                event_type="goal_step_completed", evidence=evidence("obs-step-3"),
                goal_id=goal_id, progress_delta=0.2,
            )
        goal = db.get(GoalRecord, goal_id)

    assert result["goal_progress_before"] == pytest.approx(0.75)
    assert result["goal_progress_after"] == pytest.approx(1.0)
    assert goal.progress == pytest.approx(1.0)
    assert goal.status == "completed"


def test_feedback_rejects_missing_simulation_provenance_and_unknown_event():
    entity_id = create_life()
    with SessionLocal() as db:
        with pytest.raises(ExperienceFeedbackError, match="simulation_id"):
            apply_simulated_experience(
                db, entity_id=entity_id, external_event_id="missing-origin",
                event_type="rest_completed", evidence={"observation_ids": ["obs-1"]},
            )
        with pytest.raises(ExperienceFeedbackError, match="Unsupported"):
            apply_simulated_experience(
                db, entity_id=entity_id, external_event_id="unknown-event",
                event_type="llm_says_rest", evidence=evidence("obs-2"),
            )
        assert db.query(ExperienceFeedbackRecord).filter_by(entity_id=entity_id).count() == 0
