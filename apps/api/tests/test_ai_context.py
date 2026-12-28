from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.ai.context import CognitionContextError, build_cognition_context
from app.database import SessionLocal
from app.main import app
from app.models import MemoryConsolidationCandidateRecord, MemoryEmbeddingRecord
from app.ai.memory_retrieval import memory_content_fingerprint

client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def test_context_builder_uses_scoped_relevant_nonexpired_memories_and_goals():
    entity_id = create_life()
    other_entity_id = create_life()

    relevant = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "episodic",
            "memory_tier": "long_term",
            "content": "The forest trail near the river was safe and clearly marked.",
            "importance": 0.9,
            "confidence": 0.95,
        },
    ).json()
    irrelevant = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "semantic",
            "memory_tier": "long_term",
            "content": "A distant city has a large library.",
            "importance": 0.4,
            "confidence": 0.9,
        },
    ).json()
    archived = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "episodic",
            "memory_tier": "long_term",
            "content": "The forest contains an archived observation.",
            "importance": 1.0,
        },
    ).json()
    client.post(
        f"/api/v1/life/{entity_id}/memories/{archived['memory_id']}/archive"
    )

    expired = client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "semantic",
            "memory_tier": "long_term",
            "content": "Forest trail expired record.",
            "importance": 1.0,
            "expires_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        },
    )
    assert expired.status_code == 200

    foreign = client.post(
        f"/api/v1/life/{other_entity_id}/memories",
        json={
            "memory_type": "episodic",
            "memory_tier": "long_term",
            "content": "Forest trail from another digital life.",
            "importance": 1.0,
        },
    ).json()

    active_goal = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Explore forest trail", "category": "exploration", "priority": 0.8},
    ).json()
    paused_goal = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Paused forest task"},
    ).json()
    client.patch(
        f"/api/v1/life/{entity_id}/goals/{paused_goal['goal_id']}",
        json={"status": "paused"},
    )

    with SessionLocal() as db:
        context = build_cognition_context(
            db,
            entity_id=entity_id,
            objective="Explore the safe forest trail near the river",
        )

    memory_ids = [item["memory_id"] for item in context["relevant_memories"]]
    assert memory_ids[0] == relevant["memory_id"]
    assert irrelevant["memory_id"] in memory_ids
    assert archived["memory_id"] not in memory_ids
    assert foreign["memory_id"] not in memory_ids
    assert len(memory_ids) == 2
    assert [item["goal_id"] for item in context["candidate_goals"]] == [active_goal["goal_id"]]
    assert context["drives"]["curiosity_drive"] == 0.5
    assert context["provenance"]["database_reads_only"] is True


def test_context_builder_validates_entity_objective_and_limits():
    entity_id = create_life()
    with SessionLocal() as db:
        try:
            build_cognition_context(db, entity_id="missing-life", objective="Observe")
        except CognitionContextError as error:
            assert "not found" in str(error)
        else:
            raise AssertionError("missing entity must be rejected")

        try:
            build_cognition_context(db, entity_id=entity_id, objective=" ")
        except CognitionContextError as error:
            assert "Objective" in str(error)
        else:
            raise AssertionError("empty objective must be rejected")

        try:
            build_cognition_context(db, entity_id=entity_id, objective="Observe", memory_limit=13)
        except CognitionContextError as error:
            assert "limits" in str(error)
        else:
            raise AssertionError("excessive context limit must be rejected")


def test_context_exposes_pending_memory_candidates_as_unverified_not_facts():
    entity_id = create_life()
    with SessionLocal() as db:
        db.add(MemoryConsolidationCandidateRecord(
            candidate_id=str(uuid4()),
            entity_id=entity_id,
            fingerprint="a" * 64,
            content="The blue door is closed.",
            memory_type="semantic",
            source_memory_ids=["episode-one", "episode-two"],
            evidence_count=2,
            confidence=0.8,
            status="pending",
        ))
        db.commit()
        context = build_cognition_context(db, entity_id=entity_id, objective="Observe the room")

    assert context["relevant_memories"] == []
    assert len(context["pending_memory_candidates"]) == 1
    candidate = context["pending_memory_candidates"][0]
    assert candidate["verification_state"] == "pending_review_not_a_fact"
    assert candidate["source_memory_ids"] == ["episode-one", "episode-two"]
    assert context["provenance"]["pending_memory_candidates_are_not_asserted_facts"] is True



def test_context_can_use_explicit_hybrid_embedding_query():
    from uuid import uuid4
    entity_id = create_life()
    first = client.post(f"/api/v1/life/{entity_id}/memories", json={
        "memory_type": "episodic", "memory_tier": "long_term",
        "content": "A calm blue room.", "importance": 0.5, "confidence": 0.8,
    }).json()
    second = client.post(f"/api/v1/life/{entity_id}/memories", json={
        "memory_type": "episodic", "memory_tier": "long_term",
        "content": "A loud red street.", "importance": 0.5, "confidence": 0.8,
    }).json()
    with SessionLocal() as db:
        db.add_all([
            MemoryEmbeddingRecord(
                embedding_id=str(uuid4()), memory_id=first["memory_id"], entity_id=entity_id,
                provider="context-test", model="v1", dimensions=2,
                content_sha256=memory_content_fingerprint("A calm blue room."), vector=[1.0, 0.0],
            ),
            MemoryEmbeddingRecord(
                embedding_id=str(uuid4()), memory_id=second["memory_id"], entity_id=entity_id,
                provider="context-test", model="v1", dimensions=2,
                content_sha256=memory_content_fingerprint("A loud red street."), vector=[0.0, 1.0],
            ),
        ])
        db.commit()
        context = build_cognition_context(
            db, entity_id=entity_id, objective="unrelated query",
            query_embedding=[1.0, 0.0], embedding_provider="context-test",
            embedding_model="v1",
        )
    assert context["relevant_memories"][0]["memory_id"] == first["memory_id"]
    assert context["provenance"]["memory_retrieval"]["mode"] == "hybrid"



def test_context_includes_recent_simulated_feedback_with_evidence():
    from app.ai.experience_feedback import apply_simulated_experience

    entity_id = create_life()
    with SessionLocal() as db:
        apply_simulated_experience(
            db, entity_id=entity_id, external_event_id="context-feedback-1",
            event_type="rest_completed",
            evidence={"simulation_id": "context-sim", "observation_ids": ["rest-observation"]},
        )
        context = build_cognition_context(
            db, entity_id=entity_id, objective="Decide what to do next"
        )
    assert context["drives"]["energy_need"] < 0.2
    assert len(context["recent_simulated_experiences"]) == 1
    item = context["recent_simulated_experiences"][0]
    assert item["source"] == "simulation"
    assert item["evidence"]["observation_ids"] == ["rest-observation"]
    assert context["provenance"]["recent_experience_limit"] == 8



def test_context_includes_only_entity_scoped_active_simulation_observations():
    from app.ai.simulation_world import create_simulation, add_world_object, record_observation

    entity_id = create_life()
    other_entity_id = create_life()
    with SessionLocal() as db:
        sim = create_simulation(db, entity_id=entity_id, scene_name="cognition-room", seed=4)
        other_sim = create_simulation(db, entity_id=other_entity_id, scene_name="private-room", seed=5)
        obj = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="resource", name="water", position={"x": 1, "y": 0, "z": 2},
        )
        record_observation(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            observation_type="visual", subject_object_id=obj["object_id"],
            payload={"visible": True, "label": "water"},
        )
        record_observation(
            db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
            observation_type="visual", payload={"secret": "not-for-first-life"},
        )
        context = build_cognition_context(
            db, entity_id=entity_id, objective="Find water"
        )
    world = context["simulation_world"]
    assert world["simulation_id"] == sim["simulation_id"]
    assert [item["name"] for item in world["objects"]] == ["water"]
    assert world["recent_observations"][0]["payload"]["label"] == "water"
    assert "secret" not in str(world)
    assert context["provenance"]["active_simulation_only"] is True



def test_cognition_context_includes_latest_entity_scoped_body_pose():
    import math
    from app.ai.body_kinematics import apply_body_pose, register_body_rig
    from app.ai.simulation_world import add_world_object, create_simulation

    entity_id = create_life()
    other_entity_id = create_life()
    with SessionLocal() as db:
        sim = create_simulation(db, entity_id=entity_id, scene_name="body-context", seed=8)
        other_sim = create_simulation(db, entity_id=other_entity_id, scene_name="other-body", seed=9)
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="life-body",
        )
        other_agent = add_world_object(
            db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
            kind="agent", name="foreign-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        other_rig = register_body_rig(
            db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
            object_id=other_agent["object_id"], joints=[
                {"index": 0, "name": "secret-root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"],
            rotations={"root": [0, 0, math.sin(0.1), math.cos(0.1)]},
        )
        apply_body_pose(
            db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
            rig_id=other_rig["rig_id"], rotations={},
        )
        context = build_cognition_context(db, entity_id=entity_id, objective="Check body posture")
    bodies = context["simulation_world"]["articulated_bodies"]
    assert len(bodies) == 1
    assert bodies[0]["rig_id"] == rig["rig_id"]
    assert bodies[0]["latest_pose_revision"] == 1
    assert bodies[0]["global_transforms"][0]["name"] == "root"
    perception = bodies[0]["body_perception"]
    assert perception["schema"] == "digital-life.body-perception.v1"
    assert perception["source"] == "persisted_sandbox_body_state"
    assert perception["observation_status"] == "available"
    assert perception["pose_revision"] == 1
    pose_freshness = perception["state_freshness"]["states"]["skeleton_pose"]
    assert pose_freshness["time_basis"] == "server_recorded"
    assert pose_freshness["observed_at"] is None
    assert pose_freshness["recorded_at"] is not None
    assert perception["joint_transforms"][0]["name"] == "root"
    assert perception["muscle_observation"]["status"] == "not_configured"
    assert perception["muscle_observation"]["mean_activation"] is None
    assert perception["balance_observation"]["status"] == "not_configured"
    assert "secret-root" not in str(context)


def test_context_falls_back_to_latest_paused_simulation_when_no_running_scene_exists():
    from app.ai.simulation_world import create_simulation, add_world_object, record_observation, set_simulation_status

    entity_id = create_life()
    with SessionLocal() as db:
        sim = create_simulation(db, entity_id=entity_id, scene_name="paused-collision-room", seed=41)
        obj = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="paused-agent",
        )
        record_observation(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            observation_type="collision", subject_object_id=obj["object_id"],
            payload={"collision": True, "source": "paused-scene-regression"},
        )
        set_simulation_status(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"], status="paused",
        )
        context = build_cognition_context(
            db, entity_id=entity_id, objective="Review the latest collision",
        )

    world = context["simulation_world"]
    assert world["simulation_id"] == sim["simulation_id"]
    assert world["status"] == "paused"
    assert context["provenance"]["selected_simulation_status"] == "paused"
    assert context["provenance"]["selected_simulation_is_running"] is False
    assert context["provenance"]["simulation_context_policy"] == "latest_running_else_latest_updated"
    assert world["recent_observations"][0]["payload"]["source"] == "paused-scene-regression"
    assert world["objects"][0]["name"] == "paused-agent"
    assert context["provenance"]["running_simulation_preferred_paused_fallback"] is True
    assert context["provenance"]["active_simulation_only"] is False


def test_context_prefers_running_scene_over_more_recent_paused_scene():
    from app.ai.simulation_world import create_simulation, set_simulation_status

    entity_id = create_life()
    with SessionLocal() as db:
        paused = create_simulation(db, entity_id=entity_id, scene_name="newer-paused", seed=42)
        set_simulation_status(
            db, entity_id=entity_id, simulation_id=paused["simulation_id"], status="paused",
        )
        running = create_simulation(db, entity_id=entity_id, scene_name="running-scene", seed=43)
        context = build_cognition_context(
            db, entity_id=entity_id, objective="Inspect the active environment",
        )

    assert context["simulation_world"]["simulation_id"] == running["simulation_id"]
    assert context["simulation_world"]["status"] == "running"
    assert context["provenance"]["selected_simulation_is_running"] is True
