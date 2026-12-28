import hashlib
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.ai.body_kinematics import apply_body_pose, register_body_rig
from app.ai.context import build_cognition_context
from app.ai.muscle_dynamics import configure_muscle_profile
from app.ai.joint_dynamics import configure_joint_dynamics
from app.ai.body_balance import configure_body_balance, evaluate_body_balance
from app.ai.memory_retrieval import retrieve_hybrid_memories
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import SessionLocal
from app.main import app
from app.models import BodyActionExperienceCandidateRecord, BodyActionPlanRecord, BodyBalanceFrameRecord, BodyPoseRecord, GoalRecord, MemoryRecord, MuscleActivationFrameRecord

client = TestClient(app)
BOOTSTRAP = "bootstrap-secret-for-body-action-tests-at-least-32"
PASSWORD = "long-enough-password-for-body-action-test"


def owner_headers(username):
    registered = client.post("/api/v1/auth/register", json={
        "bootstrap_token": BOOTSTRAP, "username": username, "password": PASSWORD,
    })
    assert registered.status_code == 200
    logged = client.post("/api/v1/auth/login", json={
        "username": username, "password": PASSWORD,
    })
    assert logged.status_code == 200
    return {"Authorization": "Bearer " + logged.json()["access_token"]}


def setup_body(headers):
    life = client.post("/api/v1/life", headers=headers)
    assert life.status_code == 200
    entity_id = life.json()["entity_id"]
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="body-action-api-test",
            seed=7, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="test-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "arm", "parent_index": 0,
                 "local_position_m": [0, 1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 2, "name": "left_foot", "parent_index": 0,
                 "local_position_m": [-0.5, -1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 3, "name": "right_foot", "parent_index": 0,
                 "local_position_m": [0.5, -1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="arm_flexor",
            origin_joint="root", insertion_joint="arm", target_joint="arm",
            max_isometric_force_n=100, optimal_fiber_length_m=1,
            tendon_slack_length_m=0, pennation_angle_rad=0,
            moment_arm_m=0.05, torque_axis_xyz=[0, 0, 1],
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[
                {"joint_name": "root", "mass_kg": 8, "local_com_offset_m": [0, 0, 0]},
                {"joint_name": "arm", "mass_kg": 2, "local_com_offset_m": [0, 0, 0]},
            ],
            support_joint_names=["left_foot", "right_foot"], support_radius_m=0.05,
        )
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
    return entity_id, simulation["simulation_id"], rig["rig_id"]


def create_plan(headers, entity_id, simulation_id, rig_id, revision=1, goal_id=None, goal_progress_delta=None):
    payload = {
        "expected_pose_revision": revision,
        "excitations": {"arm_flexor": 0.2},
        "delta_seconds": 0.02,
        "steps": 3,
        "source": "owner_directed",
    }
    if goal_id is not None:
        payload["goal_id"] = goal_id
    if goal_progress_delta is not None:
        payload["goal_progress_delta"] = goal_progress_delta
    return client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/action-plans",
        headers=headers,
        json=payload,
    )


def test_owner_reviews_and_executes_a_body_action_once(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-owner")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    body = created.json()
    assert body["status"] == "pending"
    assert body["execution_started"] is False

    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{body['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": body["plan_sha256"], "note": "reviewed sandbox test"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["execution_started"] is False

    executed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{body['plan_id']}/execute",
        headers=headers,
        json={"approved_plan_sha256": body["plan_sha256"]},
    )
    assert executed.status_code == 200
    result = executed.json()
    assert result["status"] == "running"
    assert result["execution_step"] == 1
    assert result["execution_result"]["steps_completed"] == 1
    assert result["resulting_pose_revision"] == 2
    assert result["external_actuators_connected"] is False

    continued = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{body['plan_id']}/continue",
        headers=headers, json={"expected_execution_step": 1, "approved_plan_sha256": body["plan_sha256"]},
    )
    assert continued.status_code == 200
    assert continued.json()["status"] == "running"
    duplicate_checkpoint = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{body['plan_id']}/continue",
        headers=headers,
        json={"approved_plan_sha256": body["plan_sha256"], "expected_execution_step": 1},
    )
    assert duplicate_checkpoint.status_code == 409
    with SessionLocal() as db:
        checkpoint_record = db.query(BodyActionPlanRecord).filter_by(plan_id=body["plan_id"]).one()
        checkpoint_poses = db.query(BodyPoseRecord).filter_by(rig_id=rig_id).order_by(BodyPoseRecord.revision).all()
    assert checkpoint_record.execution_step == 2
    assert [pose.revision for pose in checkpoint_poses] == [1, 2, 3]
    finished = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{body['plan_id']}/continue",
        headers=headers, json={"expected_execution_step": 2, "approved_plan_sha256": body["plan_sha256"]},
    )
    assert finished.status_code == 200
    result = finished.json()
    assert result["status"] == "executed"
    assert result["execution_result"]["steps_completed"] == 3
    assert result["resulting_pose_revision"] == 4

    pose_readback = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/pose",
        headers=headers,
    )
    assert pose_readback.status_code == 200
    pose_document = pose_readback.json()
    assert pose_document["schema"] == "digital-life.body-rig-pose.v1"
    assert pose_document["rig"]["joint_count"] == 4
    assert pose_document["pose"]["revision"] == 4
    assert len(pose_document["pose"]["local_transforms"]) == 4
    assert len(pose_document["pose"]["global_transforms"]) == 4
    assert pose_document["execution_scope"] == "sandbox_only"
    assert pose_document["external_actuators_connected"] is False

    from app.ai.context import build_cognition_context
    with SessionLocal() as db:
        cognition = build_cognition_context(
            db, entity_id=entity_id, objective="Review the last body action result",
        )
    feedback = cognition["simulation_world"]["articulated_bodies"][0]["body_perception"]["recent_action_feedback"]
    assert feedback["schema"] == "digital-life.body-action-feedback.v1"
    assert feedback["status"] == "executed"
    assert feedback["resulting_pose_revision"] == 4
    assert feedback["execution_result"]["steps_completed"] == 3
    assert feedback["safety_review"]["schema"] == "digital-life.body-action-safety.v1"
    assert feedback["safety_review"]["decision"] == "cleared_for_owner_review"

    duplicate = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{body['plan_id']}/execute",
        headers=headers,
        json={"approved_plan_sha256": body["plan_sha256"]},
    )
    assert duplicate.status_code == 409
    with SessionLocal() as db:
        stored = db.query(BodyActionPlanRecord).filter_by(plan_id=body["plan_id"]).one()
        poses = db.query(BodyPoseRecord).filter_by(rig_id=rig_id).order_by(BodyPoseRecord.revision).all()
    assert stored.status == "executed"
    assert [pose.revision for pose in poses] == [1, 2, 3, 4]
    assert poses[-1].global_transforms[1]["global_rotation_xyzw"] != [0.0, 0.0, 0.0, 1.0]
    assert result["safety_review"]["decision"] == "cleared_for_owner_review"



def test_goal_progress_advances_only_after_all_verified_body_action_steps(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-goal-progress")
    entity_id, simulation_id, rig_id = setup_body(headers)
    with SessionLocal() as db:
        goal = GoalRecord(
            goal_id="goal-body-action-progress",
            entity_id=entity_id,
            title="完成经审核的身体动作",
            description="仅在服务端完成全部沙盒动作步骤后增加进度",
            category="user_directed",
            priority=0.8,
            status="active",
            progress=0.2,
            source="user",
            context={},
        )
        db.add(goal)
        db.commit()

    created = create_plan(
        headers, entity_id, simulation_id, rig_id,
        goal_id="goal-body-action-progress", goal_progress_delta=0.3,
    )
    assert created.status_code == 200, created.text
    plan = created.json()
    assert plan["plan"]["goal_progress"] == {
        "goal_id": "goal-body-action-progress",
        "expected_progress": 0.2,
        "progress_delta": 0.3,
    }
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"], "note": "批准目标关联动作"},
    )
    assert reviewed.status_code == 200

    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers, json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200
    with SessionLocal() as db:
        assert db.get(GoalRecord, "goal-body-action-progress").progress == 0.2

    second = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers,
        json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert second.status_code == 200
    with SessionLocal() as db:
        assert db.get(GoalRecord, "goal-body-action-progress").progress == 0.2

    finished = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers,
        json={"expected_execution_step": 2, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert finished.status_code == 200
    assert finished.json()["status"] == "executed"
    evidence = finished.json()["execution_result"]["goal_progress"]
    assert evidence["evidence_status"] == "server_verified_sandbox_body_action"
    assert evidence["progress_before"] == 0.2
    assert evidence["progress_delta"] == 0.3
    assert evidence["progress_after"] == 0.5
    with SessionLocal() as db:
        stored_goal = db.get(GoalRecord, "goal-body-action-progress")
        stored_plan = db.get(BodyActionPlanRecord, plan["plan_id"])
        assert stored_goal.progress == 0.5
        assert stored_goal.status == "active"
        assert stored_plan.goal_id == stored_goal.goal_id
        assert stored_plan.execution_result["goal_progress"] == evidence
        cognition_context = build_cognition_context(
            db, entity_id=entity_id, objective="Review the result of the completed body action",
        )

    body = next(
        item for item in cognition_context["simulation_world"]["articulated_bodies"]
        if item["rig_id"] == rig_id
    )
    feedback = body["recent_action_feedback"]
    assert feedback["source"] == "persisted_owner_reviewed_sandbox_action"
    assert feedback["status"] == "executed"
    assert feedback["plan_id"] == plan["plan_id"]
    assert feedback["execution_result"]["goal_progress"]["evidence_status"] == "server_verified_sandbox_body_action"
    assert feedback["execution_result"]["goal_progress"]["progress_after"] == 0.5
    assert "not evidence of validated human movement" in feedback["interpretation_limit"]

    duplicate = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers,
        json={"expected_execution_step": 3, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert duplicate.status_code == 409
    with SessionLocal() as db:
        assert db.get(GoalRecord, "goal-body-action-progress").progress == 0.5


def test_goal_progress_conflict_stops_body_action_without_overwriting_new_goal_state(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-goal-stale")
    entity_id, simulation_id, rig_id = setup_body(headers)
    with SessionLocal() as db:
        db.add(GoalRecord(
            goal_id="goal-body-action-stale", entity_id=entity_id,
            title="保持目标进度版本一致", description="", category="user_directed",
            priority=0.5, status="active", progress=0.1, source="user", context={},
        ))
        db.commit()
    created = create_plan(
        headers, entity_id, simulation_id, rig_id,
        goal_id="goal-body-action-stale", goal_progress_delta=0.2,
    )
    assert created.status_code == 200, created.text
    plan = created.json()
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 200
    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers, json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200
    with SessionLocal() as db:
        goal = db.get(GoalRecord, "goal-body-action-stale")
        goal.progress = 0.4
        db.commit()
    rejected = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers,
        json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert rejected.status_code == 409
    with SessionLocal() as db:
        goal = db.get(GoalRecord, "goal-body-action-stale")
        stored = db.get(BodyActionPlanRecord, plan["plan_id"])
        poses = db.query(BodyPoseRecord).filter_by(rig_id=rig_id).order_by(BodyPoseRecord.revision).all()
        assert goal.progress == 0.4
        assert stored.status == "failed"
        assert stored.execution_step == 1
        assert [pose.revision for pose in poses] == [1, 2]


def test_goal_progress_link_requires_both_goal_and_delta(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-goal-contract")
    entity_id, simulation_id, rig_id = setup_body(headers)
    response = create_plan(
        headers, entity_id, simulation_id, rig_id,
        goal_progress_delta=0.2,
    )
    assert response.status_code == 422





def test_owner_can_step_muscle_activation_and_receive_non_actuating_torque_proposal(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("muscle-activation-owner")
    entity_id, simulation_id, rig_id = setup_body(headers)
    path = (
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}"
        f"/mhr-rigs/{rig_id}/muscle-activation-steps"
    )
    response = client.post(
        path, headers=headers,
        json={"excitations": {"arm_flexor": 0.8}, "delta_seconds": 0.02},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["actuator_status"] == "sandbox_proposal_only"
    assert result["execution_scope"] == "sandbox_only"
    assert result["pose_modified"] is False
    assert result["external_actuators_connected"] is False
    assert result["body_pose_revision"] == 1
    assert len(result["muscles"]) == 1
    muscle = result["muscles"][0]
    assert muscle["name"] == "arm_flexor"
    assert muscle["excitation"] == pytest.approx(0.8)
    assert 0.0 < muscle["activation"] < 0.8
    assert muscle["force_n"] > 0
    assert muscle["torque_nm"] > 0
    assert muscle["actuator_eligibility"] == "sandbox_only_unverified_parameters"

    with SessionLocal() as db:
        frames = db.query(MuscleActivationFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation_id, rig_id=rig_id,
        ).all()
        poses = db.query(BodyPoseRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation_id, rig_id=rig_id,
        ).all()
    assert len(frames) == 1
    assert frames[0].excitation == pytest.approx(0.8)
    assert frames[0].body_pose_revision == 1
    history = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-activation-frames",
        headers=headers,
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["body_pose_revision"] == 1
    assert history.json()[0]["revision"] == 1
    assert len(poses) == 1
    assert poses[0].revision == 1


def test_muscle_activation_step_rejects_foreign_owner_unknown_muscle_and_invalid_inputs(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("muscle-activation-scope-owner")
    foreign = owner_headers("muscle-activation-scope-foreign")
    entity_id, simulation_id, rig_id = setup_body(headers)
    path = (
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}"
        f"/mhr-rigs/{rig_id}/muscle-activation-steps"
    )
    payload = {"excitations": {"arm_flexor": 0.5}, "delta_seconds": 0.02}
    assert client.post(path, headers=foreign, json=payload).status_code == 404
    unknown = client.post(
        path, headers=headers,
        json={"excitations": {"unknown_muscle": 0.5}, "delta_seconds": 0.02},
    )
    assert unknown.status_code == 422
    boolean = client.post(
        path, headers=headers,
        json={"excitations": {"arm_flexor": True}, "delta_seconds": 0.02},
    )
    assert boolean.status_code == 422
    out_of_range = client.post(
        path, headers=headers,
        json={"excitations": {"arm_flexor": 1.1}, "delta_seconds": 0.02},
    )
    assert out_of_range.status_code == 422
    oversized_step = client.post(
        path, headers=headers,
        json={"excitations": {"arm_flexor": 0.5}, "delta_seconds": 0.5},
    )
    assert oversized_step.status_code == 422
    with SessionLocal() as db:
        assert db.query(MuscleActivationFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation_id, rig_id=rig_id,
        ).count() == 0


def test_owner_can_create_and_list_explicitly_unverified_muscle_profiles(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("muscle-profile-owner")
    entity_id, simulation_id, rig_id = setup_body(headers)
    payload = {
        "name": "api_arm_flexor",
        "origin_joint": "root",
        "insertion_joint": "arm",
        "target_joint": "arm",
        "max_isometric_force_n": 100,
        "optimal_fiber_length_m": 1,
        "tendon_slack_length_m": 0,
        "pennation_angle_rad": 0,
        "moment_arm_m": 0.05,
        "torque_axis_xyz": [0, 0, 1],
        "parameter_source_type": "assumed",
    }
    created = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-profiles",
        headers=headers, json=payload,
    )
    assert created.status_code == 200, created.text
    result = created.json()
    assert result["actuator_eligibility"] == "sandbox_only_unverified_parameters"
    assert result["parameter_provenance"]["source_type"] == "assumed"
    assert result["parameter_provenance"]["calibration_status"] == "not_calibrated"

    listed = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-profiles",
        headers=headers,
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 2
    created_profile = next(item for item in listed.json() if item["name"] == "api_arm_flexor")
    assert created_profile["actuator_eligibility"] == "sandbox_only_unverified_parameters"


def test_muscle_profile_api_enforces_owner_scope_and_source_provenance(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("muscle-profile-scope-owner")
    foreign = owner_headers("muscle-profile-scope-foreign")
    entity_id, simulation_id, rig_id = setup_body(headers)
    path = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-profiles"
    payload = {
        "name": "api_arm_flexor",
        "origin_joint": "root",
        "insertion_joint": "arm",
        "target_joint": "arm",
        "max_isometric_force_n": 100,
        "optimal_fiber_length_m": 1,
        "tendon_slack_length_m": 0,
        "pennation_angle_rad": 0,
        "moment_arm_m": 0.05,
        "torque_axis_xyz": [0, 0, 1],
    }
    assert client.post(path, headers=foreign, json=payload).status_code == 404
    incomplete_literature = {**payload, "parameter_source_type": "literature"}
    response = client.post(path, headers=headers, json=incomplete_literature)
    assert response.status_code == 422
    unknown_joint = {**payload, "insertion_joint": "not-in-this-rig"}
    response = client.post(path, headers=headers, json=unknown_joint)
    assert response.status_code == 422
    assert client.get(path, headers=foreign).status_code == 404


def test_body_action_plan_rejects_stale_pose_and_foreign_owner(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-owner-stale")
    other_headers = owner_headers("body-action-foreign")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()

    with SessionLocal() as db:
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=rig_id, rotations={"arm": [0, 0, 0.01, 0.99995]},
        )
    stale_review = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert stale_review.status_code == 409

    foreign_list = client.get(
        f"/api/v1/life/{entity_id}/body-action-plans",
        headers=other_headers,
    )
    assert foreign_list.status_code == 404



def test_body_action_plan_list_includes_step_count_and_goal_link(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-list-step-count")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()

    listed = client.get(
        f"/api/v1/life/{entity_id}/body-action-plans",
        headers=headers,
    )
    assert listed.status_code == 200
    record = next(item for item in listed.json() if item["plan_id"] == plan["plan_id"])
    assert record["steps_total"] == plan["plan"]["steps"]
    assert record["plan_sha256"] == plan["plan_sha256"]
    assert record["plan"]["excitations"] == plan["plan"]["excitations"]
    assert record["goal_id"] is None
    assert record["execution_step"] == 0


def test_body_action_plan_creation_rejects_unknown_muscles(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-owner-unknown")
    entity_id, simulation_id, rig_id = setup_body(headers)
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/action-plans",
        headers=headers,
        json={
            "expected_pose_revision": 1,
            "excitations": {"not-configured": 0.5},
            "delta_seconds": 0.02,
            "steps": 1,
        },
    )
    assert response.status_code == 422



def test_paused_life_cannot_execute_approved_body_action(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-owner-paused")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 200
    paused = client.post(
        f"/api/v1/life/{entity_id}/commands",
        headers=headers,
        json={"action": "PAUSE"},
    )
    assert paused.status_code == 200
    blocked = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers,
        json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert blocked.status_code == 409



def test_unstable_balance_blocks_plan_before_owner_approval(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-unstable")
    entity_id, simulation_id, rig_id = setup_body(headers)
    with SessionLocal() as db:
        frame = db.query(BodyBalanceFrameRecord).filter_by(rig_id=rig_id).one()
        frame.stable = False
        db.commit()
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()
    assert plan["status"] == "blocked"
    assert plan["safety_review"]["decision"] == "rejected"
    assert "body_balance_not_stable" in plan["safety_review"]["reasons"]
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 409


def test_post_step_safety_failure_rolls_back_entire_action_batch(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-post-step-failure")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()
    approved = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert approved.status_code == 200

    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers,
        json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200, started.text
    assert started.json()["execution_step"] == 1

    from app import main as api_main
    def unstable_balance(*args, **kwargs):
        return {"stable": False, "stability_margin_m": -0.01}
    monkeypatch.setattr(api_main, "evaluate_body_balance", unstable_balance)
    continued = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers,
        json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert continued.status_code == 409
    with SessionLocal() as db:
        stored = db.query(BodyActionPlanRecord).filter_by(plan_id=plan["plan_id"]).one()
        poses = db.query(BodyPoseRecord).filter_by(rig_id=rig_id).all()
    assert stored.status == "failed"
    assert stored.execution_step == 1
    assert [pose.revision for pose in poses] == [1, 2]
    checkpoint = stored.execution_result["failure_checkpoint"]
    assert checkpoint["schema"] == "digital-life.body-action-failure-checkpoint.v1"
    assert checkpoint["parent_plan_hash"] == plan["plan_sha256"]
    assert checkpoint["failed_step"] == 2
    assert checkpoint["completed_steps"] == [1]
    assert checkpoint["pose_revision"] == 2
    assert checkpoint["overall_status"] == "failed"
    assert checkpoint["full_success"] is False
    candidate = stored.execution_result["failure_experience_candidate"]
    assert candidate["status"] == "candidate_pending_review"
    assert candidate["promoted_to_confirmed_experience"] is False
    assert candidate["candidate_id"]
    with SessionLocal() as db:
        candidate_record = db.query(BodyActionExperienceCandidateRecord).filter_by(
            candidate_id=candidate["candidate_id"]
        ).one()
    assert candidate_record.status == "pending_review"
    assert candidate_record.candidate_sha256 == candidate["candidate_hash"]
    assert candidate_record.parent_plan_hash == plan["plan_sha256"]



def test_failed_body_action_can_create_new_owner_reviewed_replan(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-replan-owner")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200, created.text
    parent = created.json()

    with SessionLocal() as db:
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=rig_id, rotations={"arm": [0, 0, 0.01, 0.99995]},
        )
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation_id, rig_id=rig_id,
        )
    checkpoint = {
        "schema": "digital-life.body-action-failure-checkpoint.v1",
        "parent_plan_hash": parent["plan_sha256"],
        "failed_step": 2,
        "failure_reason": "A deterministic safety check rejected the next step",
        "completed_steps": [1],
        "partial_success_checkpoints": [],
        "world_revision": 0,
        "pose_revision": 2,
        "observed_outcome": {"status": "failed", "interruption": "safety_or_execution_failure"},
        "overall_status": "failed",
        "full_success": False,
    }
    checkpoint_canonical = json.dumps(checkpoint, sort_keys=True, separators=(",", ":"), allow_nan=False)
    checkpoint["failure_checkpoint_hash"] = hashlib.sha256(checkpoint_canonical.encode("utf-8")).hexdigest()
    candidate = {
        "schema": "digital-life.body-action-failure-experience-candidate.v1",
        "source_type": "body_action_failure",
        "parent_plan_hash": parent["plan_sha256"],
        "failure_checkpoint_hash": checkpoint["failure_checkpoint_hash"],
        "failed_step": 2,
        "failure_reason": checkpoint["failure_reason"],
        "completed_steps": [1],
        "world_revision": 0,
        "pose_revision": 2,
        "status": "candidate_pending_review",
        "promoted_to_confirmed_experience": False,
    }
    candidate_canonical = json.dumps(candidate, sort_keys=True, separators=(",", ":"), allow_nan=False)
    candidate_hash = hashlib.sha256(candidate_canonical.encode("utf-8")).hexdigest()
    candidate_id = str(uuid4())
    candidate["candidate_id"] = candidate_id
    candidate["candidate_hash"] = candidate_hash
    with SessionLocal() as db:
        stored_parent = db.get(BodyActionPlanRecord, parent["plan_id"])
        stored_parent.status = "failed"
        stored_parent.execution_result = {
            "failure_checkpoint": checkpoint,
            "failure_experience_candidate": candidate,
            "failure_recovery_status": "awaiting_replan_review",
        }
        db.add(BodyActionExperienceCandidateRecord(
            candidate_id=candidate_id,
            entity_id=entity_id,
            plan_id=parent["plan_id"],
            simulation_id=simulation_id,
            parent_plan_hash=parent["plan_sha256"],
            failure_checkpoint_hash=checkpoint["failure_checkpoint_hash"],
            candidate_sha256=candidate_hash,
            failed_step=2,
            candidate=candidate,
            status="pending_review",
            created_by=stored_parent.created_by,
        ))
        db.commit()

    listed_candidates = client.get(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates",
        headers=headers,
    )
    assert listed_candidates.status_code == 200, listed_candidates.text
    assert listed_candidates.json()[0]["candidate_id"] == candidate_id
    other_headers = owner_headers("body-action-replan-other-owner")
    # Life ownership is hidden behind 404 to avoid confirming another user's entity ID.
    assert client.get(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates",
        headers=other_headers,
    ).status_code == 404
    assert client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/review",
        headers=other_headers,
        json={"decision": "approved"},
    ).status_code == 404
    with SessionLocal() as db:
        candidate_record = db.get(BodyActionExperienceCandidateRecord, candidate_id)
        original_candidate_document = dict(candidate_record.candidate)
        tampered_candidate_document = dict(original_candidate_document)
        tampered_candidate_document["failure_reason"] = "tampered after persistence"
        candidate_record.candidate = tampered_candidate_document
        db.commit()
    tampered_review = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/review",
        headers=headers,
        json={"decision": "approved", "note": "Must reject modified candidate"},
    )
    assert tampered_review.status_code == 409
    with SessionLocal() as db:
        candidate_record = db.get(BodyActionExperienceCandidateRecord, candidate_id)
        candidate_record.candidate = original_candidate_document
        db.commit()
    # A pending candidate must not authorize replanning before its owner review.
    pending_replan = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{parent['plan_id']}/replan",
        headers=headers,
        json={
            "expected_pose_revision": 2,
            "excitations": {"arm_flexor": 0.15},
            "delta_seconds": 0.02,
            "steps": 2,
            "source": "owner_directed",
            "replan_reason": "Must wait for explicit candidate approval",
        },
    )
    assert pending_replan.status_code == 409
    assert "owner approval" in pending_replan.json()["detail"]
    pending_promotion = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/promote",
        headers=headers,
    )
    assert pending_promotion.status_code == 409
    reviewed_candidate = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/review",
        headers=headers,
        json={"decision": "approved", "note": "Failure cause reviewed by owner"},
    )
    assert reviewed_candidate.status_code == 200, reviewed_candidate.text
    assert reviewed_candidate.json()["status"] == "approved"
    assert reviewed_candidate.json()["promoted_to_confirmed_experience"] is False
    assert reviewed_candidate.json()["memory_promotion"] == "not_performed"
    promoted = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/promote",
        headers=headers,
    )
    assert promoted.status_code == 200, promoted.text
    promoted_body = promoted.json()
    assert promoted_body["memory_promotion"] == "created"
    assert promoted_body["created"] is True
    assert promoted_body["persistent_memory_created"] is True
    assert promoted_body["external_actuators_connected"] is False
    assert promoted_body["memory"]["memory_type"] == "episodic"
    assert promoted_body["memory"]["memory_tier"] == "short_term"
    assert promoted_body["memory"]["context"]["candidate_id"] == candidate_id
    assert promoted_body["memory"]["context"]["general_rule_inferred"] is False
    assert promoted_body["memory"]["context"]["sandbox_only"] is True
    other_promotion = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/promote",
        headers=other_headers,
    )
    assert other_promotion.status_code == 404
    repeated_promotion = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/promote",
        headers=headers,
    )
    assert repeated_promotion.status_code == 200, repeated_promotion.text
    assert repeated_promotion.json()["memory_promotion"] == "already_promoted"
    assert repeated_promotion.json()["created"] is False
    assert repeated_promotion.json()["memory"]["memory_id"] == promoted_body["memory"]["memory_id"]
    with SessionLocal() as db:
        memory_record = db.get(MemoryRecord, promoted_body["memory"]["memory_id"])
        candidate_record = db.get(BodyActionExperienceCandidateRecord, candidate_id)
        assert memory_record is not None
        assert memory_record.context["candidate_sha256"] == candidate_hash
        assert candidate_record.promoted_memory_id == memory_record.memory_id
        retrieved = retrieve_hybrid_memories(
            db, entity_id=entity_id, objective="沙盒身体动作失败事件", limit=8,
        )
        assert any(item["memory_id"] == memory_record.memory_id for item in retrieved["memories"])
    promoted_candidates = client.get(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates?status=approved",
        headers=headers,
    )
    assert promoted_candidates.status_code == 200
    assert promoted_candidates.json()[0]["promoted_memory_id"] == promoted_body["memory"]["memory_id"]
    # Malformed persisted evidence must return a controlled conflict, not a server error.
    with SessionLocal() as db:
        parent_record = db.get(BodyActionPlanRecord, parent["plan_id"])
        original_execution_result = dict(parent_record.execution_result)
        malformed_result = dict(original_execution_result)
        malformed_candidate = dict(malformed_result["failure_experience_candidate"])
        malformed_candidate["non_finite_probe"] = float("nan")
        malformed_result["failure_experience_candidate"] = malformed_candidate
        parent_record.execution_result = malformed_result
        db.commit()
    malformed_replan = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{parent['plan_id']}/replan",
        headers=headers,
        json={
            "expected_pose_revision": 2,
            "excitations": {"arm_flexor": 0.15},
            "delta_seconds": 0.02,
            "steps": 2,
            "source": "owner_directed",
            "replan_reason": "Malformed evidence must fail closed",
        },
    )
    assert malformed_replan.status_code == 409
    with SessionLocal() as db:
        parent_record = db.get(BodyActionPlanRecord, parent["plan_id"])
        parent_record.execution_result = original_execution_result
        db.commit()
    repeated_review = client.post(
        f"/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/review",
        headers=headers,
        json={"decision": "rejected", "note": "A second review must not overwrite the first"},
    )
    assert repeated_review.status_code == 409

    replanned = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{parent['plan_id']}/replan",
        headers=headers,
        json={
            "expected_pose_revision": 2,
            "excitations": {"arm_flexor": 0.15},
            "delta_seconds": 0.02,
            "steps": 2,
            "source": "owner_directed",
            "replan_reason": "Reduce the arm excitation after the previous safety rejection",
        },
    )
    assert replanned.status_code == 200, replanned.text
    result = replanned.json()
    assert result["parent_plan_id"] == parent["plan_id"]
    assert result["failure_experience_candidate_id"] == candidate_id
    assert result["status"] == "pending"
    assert result["approval_required"] is True
    assert result["execution_started"] is False
    assert result["plan"]["replan_lineage"]["parent_plan_hash"] == parent["plan_sha256"]
    assert result["plan"]["replan_lineage"]["reapproval_required"] is True
    assert result["plan"]["replan_lineage"]["automatic_execution"] is False
    assert result["plan"]["replan_lineage"]["completed_steps"] == [1]
    assert result["plan"]["replan_lineage"]["resume_from_step"] == 2
    assert result["plan"]["replan_lineage"]["skip_completed_steps"] is True
    assert result["plan"]["excitations"] == {"arm_flexor": 0.15}

    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{result['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": result["plan_sha256"], "note": "Replan reviewed"},
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["status"] == "approved"
    assert reviewed.json()["execution_started"] is False
    with SessionLocal() as db:
        stored_replan = db.get(BodyActionPlanRecord, result["plan_id"])
        assert stored_replan.status == "approved"
        assert stored_replan.execution_step == 0
        assert stored_replan.execution_result["approval_required"] is True
        assert stored_replan.execution_result["execution_started"] is False

    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{result['plan_id']}/execute",
        headers=headers, json={"approved_plan_sha256": result["plan_sha256"]},
    )
    assert started.status_code == 200, started.text
    assert started.json()["execution_step"] == 1
    from app import main as api_main
    def unstable_balance(*args, **kwargs):
        return {"stable": False, "stability_margin_m": -0.01}
    monkeypatch.setattr(api_main, "evaluate_body_balance", unstable_balance)
    failed_again = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{result['plan_id']}/continue",
        headers=headers,
        json={"expected_execution_step": 1, "approved_plan_sha256": result["plan_sha256"]},
    )
    assert failed_again.status_code == 409
    with SessionLocal() as db:
        stored_replan = db.get(BodyActionPlanRecord, result["plan_id"])
        assert stored_replan.status == "failed"
        next_checkpoint = stored_replan.execution_result["failure_checkpoint"]
        assert next_checkpoint["failed_step"] == 3
        assert next_checkpoint["completed_steps"] == [1, 2]
        assert next_checkpoint["pose_revision"] == 3


def test_body_action_can_pause_resume_and_cancel_between_checkpoints(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-pause-resume")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 200

    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers, json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200
    assert started.json()["execution_step"] == 1

    paused = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/pause",
        headers=headers,
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    blocked_continue = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers, json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert blocked_continue.status_code == 409

    resumed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/resume",
        headers=headers, json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "running"
    assert resumed.json()["execution_step"] == 1

    continued = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers, json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert continued.status_code == 200
    assert continued.json()["execution_step"] == 2

    cancelled = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/cancel",
        headers=headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["execution_step"] == 2

    after_cancel = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers, json={"expected_execution_step": 2, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert after_cancel.status_code == 409


def test_resume_rejects_pose_changed_while_paused(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-stale-resume")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    plan = created.json()
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 200
    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers, json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200
    paused = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/pause",
        headers=headers,
    )
    assert paused.status_code == 200
    with SessionLocal() as db:
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=rig_id, rotations={"arm": [0, 0, 0.01, 0.99995]},
        )
    resumed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/resume",
        headers=headers, json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert resumed.status_code == 409
    with SessionLocal() as db:
        stored = db.query(BodyActionPlanRecord).filter_by(plan_id=plan["plan_id"]).one()
    assert stored.status == "failed"
    assert stored.execution_result["interruption"] == "stale_checkpoint"



def test_life_pause_interlock_blocks_checkpoint_continuation(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-life-pause-checkpoint")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    plan = created.json()
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 200
    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers, json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200
    paused_life = client.post(
        f"/api/v1/life/{entity_id}/commands",
        headers=headers, json={"action": "PAUSE"},
    )
    assert paused_life.status_code == 200
    blocked = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/continue",
        headers=headers, json={"expected_execution_step": 1, "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert blocked.status_code == 409
    with SessionLocal() as db:
        stored = db.query(BodyActionPlanRecord).filter_by(plan_id=plan["plan_id"]).one()
    assert stored.status == "running"
    assert stored.execution_step == 1



def test_body_rig_pose_readback_is_owner_and_simulation_scoped(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    owner = owner_headers("body-pose-readback-owner")
    foreign = owner_headers("body-pose-readback-foreign")
    entity_id, simulation_id, rig_id = setup_body(owner)

    own = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/pose",
        headers=owner,
    )
    assert own.status_code == 200
    assert own.json()["pose"]["revision"] == 1

    foreign_access = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/pose",
        headers=foreign,
    )
    assert foreign_access.status_code == 404

    missing_rig = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/missing/pose",
        headers=owner,
    )
    assert missing_rig.status_code == 404

    missing_simulation = client.get(
        f"/api/v1/life/{entity_id}/simulations/missing/mhr-rigs/{rig_id}/pose",
        headers=owner,
    )
    assert missing_simulation.status_code == 404



def test_mhr_frame_ingestion_cannot_overwrite_active_body_action_checkpoint(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    headers = owner_headers("body-action-frame-lock")
    entity_id, simulation_id, rig_id = setup_body(headers)
    created = create_plan(headers, entity_id, simulation_id, rig_id)
    assert created.status_code == 200
    plan = created.json()
    reviewed = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/review",
        headers=headers,
        json={"decision": "approved", "approved_plan_sha256": plan["plan_sha256"]},
    )
    assert reviewed.status_code == 200
    started = client.post(
        f"/api/v1/life/{entity_id}/body-action-plans/{plan['plan_id']}/execute",
        headers=headers,
        json={"approved_plan_sha256": plan["plan_sha256"]},
    )
    assert started.status_code == 200
    assert started.json()["status"] == "running"

    blocked = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/frames",
        headers=headers,
        json={"expected_revision": 2, "skeleton": {}},
    )
    assert blocked.status_code == 409
    assert "locked while a server-side body action checkpoint is active" in blocked.json()["detail"]
    with SessionLocal() as db:
        stored = db.query(BodyActionPlanRecord).filter_by(plan_id=plan["plan_id"]).one()
        poses = db.query(BodyPoseRecord).filter_by(rig_id=rig_id).order_by(BodyPoseRecord.revision).all()
    assert stored.execution_step == 1
    assert [pose.revision for pose in poses] == [1, 2]
