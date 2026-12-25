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



def test_fixed_step_moves_objects_and_records_collision_observation():
    from app.ai.simulation_world import step_simulation

    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        moving = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="agent",
            properties={"velocity": {"x": 1.0, "y": 0.0, "z": 0.0}, "collision_radius": 0.5},
            position={"x": 0.0, "y": 0.0, "z": 0.0},
        )
        fixed = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="prop", name="wall",
            properties={"collision_radius": 0.5},
            position={"x": 1.0, "y": 0.0, "z": 0.0},
        )
        result = step_simulation(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"], delta_seconds=0.5
        )
        stored = db.get(WorldObservationRecord, db.query(WorldObservationRecord).filter_by(
            simulation_id=sim["simulation_id"], observation_type="collision"
        ).one().observation_id)
    assert result["tick_index"] == 1
    assert result["simulation_time_seconds"] == pytest.approx(0.5)
    assert result["object_updates"][0]["object_id"] == moving["object_id"]
    assert result["object_updates"][0]["after"]["x"] == pytest.approx(0.5)
    assert len(result["collisions"]) == 1
    assert result["collisions"][0]["object_a"] == moving["object_id"]
    assert result["collisions"][0]["object_b"] == fixed["object_id"]
    assert stored.payload["penetration"] == pytest.approx(0.0)


def test_simulation_step_rejects_unbounded_delta_and_velocity():
    from app.ai.simulation_world import SimulationWorldError, step_simulation

    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        with pytest.raises(SimulationWorldError, match="at most 1 second"):
            step_simulation(db, entity_id=entity_id, simulation_id=sim["simulation_id"], delta_seconds=2.0)
        add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="fast-agent",
            properties={"velocity": {"x": 1001}},
        )
        with pytest.raises(SimulationWorldError, match="Velocity components"):
            step_simulation(db, entity_id=entity_id, simulation_id=sim["simulation_id"], delta_seconds=0.1)
