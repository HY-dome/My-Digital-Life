import pytest
from fastapi.testclient import TestClient

from app.ai.simulation_world import (
    SimulationWorldError,
    add_world_object,
    create_simulation,
    record_observation,
    record_simulation_event,
    set_simulation_status,
)
from app.database import SessionLocal
from app.main import app
from app.models import DriveStateRecord, SimulationEventRecord, WorldObservationRecord


client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def make_simulation(entity_id):
    with SessionLocal() as db:
        return create_simulation(
            db, entity_id=entity_id, scene_name="test-room", seed=17,
            world_state={"gravity": 9.81, "time_scale": 1.0},
        )


def make_observation(entity_id, simulation_id, kind="system"):
    with SessionLocal() as db:
        return record_observation(
            db, entity_id=entity_id, simulation_id=simulation_id,
            observation_type=kind, payload={"result": "verified"},
        )


def test_simulation_objects_and_observations_are_persisted_and_scoped():
    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        obj = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="hazard", name="wet-floor",
            properties={"severity": 0.4}, position={"x": 1.0, "y": 0.0, "z": -2.0},
        )
    obs = make_observation(entity_id, sim["simulation_id"], "visual")
    with SessionLocal() as db:
        stored = db.get(WorldObservationRecord, obs["observation_id"])
    assert stored is not None
    assert stored.subject_object_id is None
    assert obj["kind"] == "hazard"
    assert sim["status"] == "running"


def test_event_requires_real_observation_from_same_simulation():
    entity_id = create_life()
    sim_a = make_simulation(entity_id)
    sim_b = make_simulation(entity_id)
    obs_a = make_observation(entity_id, sim_a["simulation_id"])
    with SessionLocal() as db:
        with pytest.raises(SimulationWorldError, match="persisted observation"):
            record_simulation_event(
                db, entity_id=entity_id, simulation_id=sim_b["simulation_id"],
                external_event_id="cross-sim-event", event_type="rest_completed",
                observation_ids=[obs_a["observation_id"]],
            )


def test_verified_simulation_event_updates_drive_once_and_is_idempotent():
    entity_id = create_life()
    sim = make_simulation(entity_id)
    obs = make_observation(entity_id, sim["simulation_id"])
    with SessionLocal() as db:
        first = record_simulation_event(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            external_event_id="rest-001", event_type="rest_completed",
            observation_ids=[obs["observation_id"]],
        )
        second = record_simulation_event(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            external_event_id="rest-001", event_type="rest_completed",
            observation_ids=[obs["observation_id"]],
        )
        drives = db.get(DriveStateRecord, entity_id)
        event = db.query(SimulationEventRecord).filter_by(
            simulation_id=sim["simulation_id"], external_event_id="rest-001"
        ).one()
    assert first["status"] == "processed"
    assert second["duplicate"] is True
    assert drives.revision == 1
    assert drives.energy_need == pytest.approx(0.02)
    assert event.feedback_id == first["feedback_id"]


def test_simulation_status_transitions_are_enforced():
    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        paused = set_simulation_status(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"], status="paused"
        )
        assert paused["status"] == "paused"
        with pytest.raises(SimulationWorldError, match="Invalid simulation transition"):
            record_observation(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                observation_type="system", payload={"should_fail": True},
            )
        resumed = set_simulation_status(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"], status="running"
        )
        assert resumed["status"] == "running"
        completed = set_simulation_status(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"], status="completed"
        )
        assert completed["status"] == "completed"
        with pytest.raises(SimulationWorldError, match="Invalid simulation transition"):
            set_simulation_status(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"], status="running"
            )
