import pytest
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select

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
from app.models import DriveStateRecord, GoalRecord, SimulationEventRecord, WorldObservationRecord, WorldObjectTrackRecord, CameraSourceHeartbeatRecord, CameraCalibrationRecord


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
    assert result["object_updates"][0]["revision"] == 2
    assert len(result["collisions"]) == 1
    assert {result["collisions"][0]["object_a"], result["collisions"][0]["object_b"]} == {
        moving["object_id"], fixed["object_id"],
    }
    assert stored.payload["penetration"] == pytest.approx(0.5)
    stale_camera_update = client.post(
        f"/api/v1/life/{entity_id}/simulations/{sim['simulation_id']}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": moving["object_id"],
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.99,
                    "position": {"x": 50.0},
                },
            },
        },
    )
    assert stale_camera_update.status_code == 200
    assert stale_camera_update.json()["world_update"]["reason"] == "stale_object_revision"
    assert stale_camera_update.json()["world_update"]["object_revision"] == 2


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



def test_articulated_body_forward_kinematics_and_joint_limits_are_persisted():
    import math
    from app.ai.body_kinematics import apply_body_pose, register_body_rig
    from app.models import BodyPoseRecord

    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="humanoid",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], rig_format="generic_local_v1",
            joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "hand", "parent_index": 0,
                 "local_position_m": [1, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
            joint_limits={"hand": {"min": [-0.2, -0.2, -0.25], "max": [0.2, 0.2, 0.25]}},
        )
        pose = apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"],
            rotations={
                "root": [0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4)],
                "hand": [0, 0, math.sin(0.5), math.cos(0.5)],
            },
        )
        stored = db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"], revision=1).one()
    hand = pose["global_transforms"][1]
    assert pose["revision"] == 1
    assert hand["global_position_m"][0] == pytest.approx(0.0, abs=1e-6)
    assert hand["global_position_m"][1] == pytest.approx(1.0, abs=1e-6)
    assert pose["limit_hits"][0]["joint"] == "hand"
    assert pose["limit_hits"][0]["applied_euler_xyz"][2] == pytest.approx(0.25)
    assert stored.global_transforms == pose["global_transforms"]


def test_body_rig_rejects_cycles_and_cross_entity_access():
    from app.ai.body_kinematics import BodyKinematicsError, apply_body_pose, register_body_rig

    entity_id = create_life()
    other_entity_id = create_life()
    sim = make_simulation(entity_id)
    other_sim = make_simulation(other_entity_id)
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="humanoid",
        )
        invalid_joints = [
            {"index": 0, "name": "root", "parent_index": 1,
             "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            {"index": 1, "name": "child", "parent_index": 0,
             "local_position_m": [0, 1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
        ]
        with pytest.raises(BodyKinematicsError, match="exactly one root"):
            register_body_rig(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                object_id=agent["object_id"], joints=invalid_joints,
            )
        valid = [{
            "index": 0, "name": "root", "parent_index": -1,
            "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1],
        }]
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], joints=valid,
        )
        with pytest.raises(BodyKinematicsError, match="not found"):
            apply_body_pose(
                db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
                rig_id=rig["rig_id"], rotations={},
            )



def test_mhr_global_skeleton_is_converted_and_reconstructed_as_local_rig():
    import math
    from app.ai.body_kinematics import apply_body_pose, register_mhr_body_rig

    entity_id = create_life()
    sim = make_simulation(entity_id)
    root_rotation = [0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4)]
    skeleton = {
        "space": "global", "coordinate_units": "meters",
        "quaternion_order": "xyzw", "scale_semantics": "uniform_multiplicative",
        "joint_count": 2,
        "joints": [
            {"index": 0, "name": "root", "parent_index": -1,
             "global_position_m": [0, 0, 0], "global_rotation_xyzw": root_rotation,
             "global_scale": 1.0},
            {"index": 1, "name": "hand", "parent_index": 0,
             "global_position_m": [1, 0, 0], "global_rotation_xyzw": root_rotation,
             "global_scale": 1.0},
        ],
    }
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="mhr-human",
        )
        rig = register_mhr_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], skeleton=skeleton,
        )
        pose = apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
    assert rig["source_skeleton_space"] == "global"
    assert rig["stored_skeleton_space"] == "local"
    assert pose["global_transforms"][1]["global_position_m"] == pytest.approx([1, 0, 0])
    assert pose["global_transforms"][1]["global_rotation_xyzw"] == pytest.approx(root_rotation)
    assert pose["global_transforms"][1]["global_scale"] == pytest.approx(1.0)



def test_joint_keyframe_interpolation_uses_shortest_arc_slerp():
    import math
    from app.ai.body_kinematics import BodyKinematicsError, interpolate_joint_rotations

    start = {"root": [0, 0, 0, 1], "arm": [0, 0, 0, 1]}
    end = {"root": [0, 0, 1, 0], "arm": [0, 0, -1, 0]}
    midpoint = interpolate_joint_rotations(start, end, 0.5)
    expected = math.sqrt(0.5)
    assert midpoint["root"] == pytest.approx([0, 0, expected, expected])
    assert midpoint["arm"] == pytest.approx([0, 0, -expected, expected])
    assert interpolate_joint_rotations(start, end, 0.0)["root"] == pytest.approx(start["root"])
    assert interpolate_joint_rotations(start, end, 1.0)["root"] == pytest.approx(end["root"])
    with pytest.raises(BodyKinematicsError, match="same joint names"):
        interpolate_joint_rotations(start, {"root": end["root"]}, 0.5)
    with pytest.raises(BodyKinematicsError, match="between 0 and 1"):
        interpolate_joint_rotations(start, end, 1.5)



def test_muscle_activation_produces_bounded_auditable_joint_torque():
    import math
    from app.ai.body_kinematics import register_body_rig, apply_body_pose
    from app.ai.muscle_dynamics import configure_muscle_profile, step_muscle_activation
    from app.models import MuscleActivationFrameRecord

    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="muscle-test-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"],
            joints=[
                {"index": 0, "name": "origin", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "insertion", "parent_index": 0,
                 "local_position_m": [0.1, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        muscle = configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], name="elbow-flexor",
            origin_joint="origin", insertion_joint="insertion",
            target_joint="origin", max_isometric_force_n=100,
            optimal_fiber_length_m=0.05, tendon_slack_length_m=0.05,
            pennation_angle_rad=0.0, moment_arm_m=0.03,
            torque_axis_xyz=[0, 0, 1], activation_tau_s=0.04,
        )
        result = step_muscle_activation(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], excitations={"elbow-flexor": 1.0},
            delta_seconds=0.1,
        )
        stored = db.query(MuscleActivationFrameRecord).filter_by(
            muscle_id=muscle["muscle_id"], revision=1,
        ).one()
        from app.ai.context import build_cognition_context
        cognition = build_cognition_context(db, entity_id=entity_id, objective="Check muscle state")
    expected_activation = 1 - math.exp(-0.1 / 0.04)
    assert result["muscles"][0]["activation"] == pytest.approx(expected_activation)
    assert result["muscles"][0]["normalized_fiber_length"] == pytest.approx(1.0)
    assert result["muscles"][0]["force_n"] == pytest.approx(expected_activation * 100)
    assert result["joint_torque_vectors_nm"]["origin"][2] == pytest.approx(expected_activation * 3)
    assert result["actuator_status"] == "sandbox_proposal_only"
    assert stored.activation == pytest.approx(expected_activation)
    body_context = cognition["simulation_world"]["articulated_bodies"][0]
    assert body_context["muscles"][0]["name"] == "elbow-flexor"
    assert body_context["muscles"][0]["activation"] == pytest.approx(expected_activation)


def test_muscle_activation_rejects_unknown_muscles_and_invalid_time_step():
    from app.ai.body_kinematics import register_body_rig, apply_body_pose
    from app.ai.muscle_dynamics import MuscleDynamicsError, configure_muscle_profile, step_muscle_activation

    entity_id = create_life()
    other_entity_id = create_life()
    sim = make_simulation(entity_id)
    other_sim = make_simulation(other_entity_id)
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="muscle-test-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "hand", "parent_index": 0,
                 "local_position_m": [0.1, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], name="test-muscle",
            origin_joint="root", insertion_joint="hand", target_joint="root",
            max_isometric_force_n=50, optimal_fiber_length_m=0.05,
            tendon_slack_length_m=0.05, pennation_angle_rad=0,
            moment_arm_m=0.02, torque_axis_xyz=[1, 0, 0],
        )
        with pytest.raises(MuscleDynamicsError, match="pose is required"):
            step_muscle_activation(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                rig_id=rig["rig_id"], excitations={}, delta_seconds=0.02,
            )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        with pytest.raises(MuscleDynamicsError, match="unknown muscle"):
            step_muscle_activation(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                rig_id=rig["rig_id"], excitations={"not-a-muscle": 1.0},
                delta_seconds=0.02,
            )
        with pytest.raises(MuscleDynamicsError, match="supported range"):
            step_muscle_activation(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                rig_id=rig["rig_id"], excitations={"test-muscle": 1.0},
                delta_seconds=2.0,
            )
        with pytest.raises(MuscleDynamicsError, match="not found"):
            step_muscle_activation(
                db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
                rig_id=rig["rig_id"], excitations={}, delta_seconds=0.02,
            )



def test_muscle_torque_drives_bounded_joint_dynamics_and_new_body_pose():
    from app.ai.body_kinematics import register_body_rig, apply_body_pose
    from app.ai.muscle_dynamics import configure_muscle_profile, step_muscle_activation
    from app.ai.joint_dynamics import configure_joint_dynamics, step_body_control
    from app.models import JointDynamicsFrameRecord, BodyPoseRecord

    entity_id = create_life()
    sim = make_simulation(entity_id)
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="dynamics-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "hand", "parent_index": 0,
                 "local_position_m": [0.1, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], name="rotator",
            origin_joint="root", insertion_joint="hand", target_joint="root",
            max_isometric_force_n=100, optimal_fiber_length_m=0.05,
            tendon_slack_length_m=0.05, pennation_angle_rad=0,
            moment_arm_m=0.03, torque_axis_xyz=[0, 0, 1],
            activation_tau_s=0.01,
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], joint_name="root",
            inertia_kg_m2=[0.01, 0.01, 0.01],
            damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[0.2, 0.2, 0.2],
            max_speed_rad_s=[2, 2, 2],
        )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], excitations={"rotator": 1.0},
            delta_seconds=0.01,
        )
        state = db.query(JointDynamicsFrameRecord).filter_by(
            rig_id=rig["rig_id"], revision=1,
        ).one()
        pose = db.query(BodyPoseRecord).filter_by(
            rig_id=rig["rig_id"], revision=2,
        ).one()
        from app.ai.context import build_cognition_context
        cognition = build_cognition_context(db, entity_id=entity_id, objective="Inspect proprioception")
    assert result["control_status"] == "sandbox_only"
    assert result["muscle_state"]["muscles"][0]["activation"] > 0
    assert result["joint_state"]["dynamics_status"] == "sandbox_simulation_only"
    assert state.applied_torque_nm[2] == pytest.approx(0.2)
    assert state.angular_velocity_xyz_rad_s[2] == pytest.approx(0.2)
    assert state.angle_xyz_rad[2] == pytest.approx(0.002)
    assert result["joint_state"]["body_pose_revision"] == 2
    assert pose.global_transforms[1]["global_position_m"] != pytest.approx([0.1, 0, 0])
    proprioception = cognition["simulation_world"]["articulated_bodies"][0]["joint_dynamics"][0]
    assert proprioception["joint_name"] == "root"
    assert proprioception["angle_xyz_rad"][2] == pytest.approx(0.002)


def test_joint_dynamics_rejects_invalid_profile_and_unowned_rig():
    from app.ai.body_kinematics import register_body_rig, apply_body_pose
    from app.ai.joint_dynamics import JointDynamicsError, configure_joint_dynamics, step_joint_dynamics

    entity_id = create_life()
    other_entity_id = create_life()
    sim = make_simulation(entity_id)
    other_sim = make_simulation(other_entity_id)
    with SessionLocal() as db:
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            kind="agent", name="joint-dynamics-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            object_id=agent["object_id"], joints=[{
                "index": 0, "name": "root", "parent_index": -1,
                "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1],
            }],
        )
        with pytest.raises(JointDynamicsError, match="outside supported bounds"):
            configure_joint_dynamics(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                rig_id=rig["rig_id"], joint_name="root",
                inertia_kg_m2=[0, 1, 1], damping_nm_s_rad=[0, 0, 0],
                max_torque_nm=[1, 1, 1], max_speed_rad_s=[1, 1, 1],
            )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=sim["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        with pytest.raises(JointDynamicsError, match="not found"):
            step_joint_dynamics(
                db, entity_id=other_entity_id, simulation_id=other_sim["simulation_id"],
                rig_id=rig["rig_id"], delta_seconds=0.01,
            )
        with pytest.raises(JointDynamicsError, match="between 0.001 and 0.05"):
            step_joint_dynamics(
                db, entity_id=entity_id, simulation_id=sim["simulation_id"],
                rig_id=rig["rig_id"], delta_seconds=0.2,
            )


def test_simulation_observation_and_event_api_connects_feedback_to_cognition():
    from app.ai.context import build_cognition_context

    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "api-feedback-room", "seed": 23, "world_state": {}},
    )
    assert simulation.status_code == 200
    simulation_id = simulation.json()["simulation_id"]

    observation = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "system",
            "payload": {"event": "rest_completed", "result": "rest period ended"},
        },
    )
    assert observation.status_code == 200
    observation_id = observation.json()["observation_id"]

    event_payload = {
        "external_event_id": "api-rest-event-001",
        "event_type": "rest_completed",
        "observation_ids": [observation_id],
        "payload": {},
    }
    first = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/events",
        json=event_payload,
    )
    second = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/events",
        json=event_payload,
    )
    assert first.status_code == 200
    assert first.json()["status"] == "processed"
    assert first.json()["duplicate"] is False
    assert second.status_code == 200
    assert second.json()["duplicate"] is True

    with SessionLocal() as db:
        drives = db.get(DriveStateRecord, entity_id)
        context = build_cognition_context(
            db, entity_id=entity_id, objective="Choose the next safe activity"
        )
    assert drives.revision == 1
    assert drives.energy_need == pytest.approx(0.02)
    assert context["drives"]["energy_need"] == pytest.approx(0.02)
    assert context["recent_simulated_experiences"][0]["event_type"] == "rest_completed"
    assert context["recent_simulated_experiences"][0]["source"] == "simulation"
    assert context["simulation_world"]["recent_events"][0]["status"] == "processed"
    assert observation_id in context["simulation_world"]["recent_events"][0]["observation_ids"]


def test_simulation_event_api_rejects_observation_from_another_simulation():
    entity_id = create_life()
    first_simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "first-room", "seed": 1, "world_state": {}},
    ).json()
    second_simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "second-room", "seed": 2, "world_state": {}},
    ).json()
    observation = client.post(
        f"/api/v1/life/{entity_id}/simulations/{first_simulation['simulation_id']}/observations",
        json={"observation_type": "system", "payload": {"source": "first-room"}},
    )
    assert observation.status_code == 200

    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{second_simulation['simulation_id']}/events",
        json={
            "external_event_id": "cross-simulation-event",
            "event_type": "rest_completed",
            "observation_ids": [observation.json()["observation_id"]],
            "payload": {},
        },
    )
    assert response.status_code == 422
    assert "persisted observation" in response.json()["detail"]


def test_simulation_observation_api_rejects_naive_timestamp_and_oversized_payload():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "validation-room", "seed": 3, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]

    naive_time = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "system",
            "payload": {},
            "observed_at": "2026-12-28T12:00:00",
        },
    )
    assert naive_time.status_code == 422

    oversized = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "system",
            "payload": {"text": "x" * 4100},
        },
    )
    assert oversized.status_code == 422


def test_simulation_world_http_routes_create_step_read_and_pause():
    entity_id = create_life()
    created = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "browser-playground", "seed": 29, "world_state": {"gravity": 9.81}},
    )
    assert created.status_code == 200
    simulation_id = created.json()["simulation_id"]

    agent = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={
            "kind": "agent", "name": "digital-human",
            "properties": {"velocity": {"x": 1.0, "y": 0.0, "z": 0.0}, "collision_radius": 0.5},
            "position": {"x": 0.0, "y": 0.0, "z": 0.0},
        },
    )
    prop = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "wall", "properties": {"collision_radius": 0.5}, "position": {"x": 1.0, "y": 0.0, "z": 0.0}},
    )
    assert agent.status_code == 200
    assert prop.status_code == 200

    tick = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/ticks",
        json={"delta_seconds": 0.5},
    )
    assert tick.status_code == 200
    assert tick.json()["tick_index"] == 1
    assert tick.json()["object_updates"][0]["after"]["x"] == pytest.approx(0.5)
    assert len(tick.json()["collisions"]) == 1

    world = client.get(f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world")
    assert world.status_code == 200
    assert len(world.json()["objects"]) == 2
    assert len(world.json()["observations"]) == 1
    assert world.json()["ticks"][0]["tick_index"] == 1

    paused = client.patch(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/status",
        json={"status": "paused"},
    )
    assert paused.status_code == 200
    rejected_tick = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/ticks",
        json={"delta_seconds": 0.1},
    )
    assert rejected_tick.status_code == 409


def test_simulation_world_routes_enforce_entity_ownership_and_bounded_steps():
    entity_id = create_life()
    other_entity_id = create_life()
    simulation = make_simulation(entity_id)
    simulation_id = simulation["simulation_id"]

    hidden_world = client.get(f"/api/v1/life/{other_entity_id}/simulations/{simulation_id}/world")
    assert hidden_world.status_code == 404

    oversized = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/ticks",
        json={"delta_seconds": 1.5},
    )
    assert oversized.status_code == 422

    missing_simulation = client.post(
        f"/api/v1/life/{other_entity_id}/simulations/{simulation_id}/ticks",
        json={"delta_seconds": 0.1},
    )
    assert missing_simulation.status_code == 404


def test_simulation_event_cannot_claim_goal_progress_without_verified_plan_execution():
    entity_id = create_life()
    goal = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Explore the test room", "category": "exploration"},
    )
    assert goal.status_code == 200
    goal_id = goal.json()["goal_id"]
    activated = client.patch(
        f"/api/v1/life/{entity_id}/goals/{goal_id}",
        json={"status": "active"},
    )
    assert activated.status_code == 200

    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "unverified-goal-progress", "seed": 41, "world_state": {}},
    )
    simulation_id = simulation.json()["simulation_id"]
    observation = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={"observation_type": "system", "payload": {"claimed": "goal step completed"}},
    )
    assert observation.status_code == 200

    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/events",
        json={
            "external_event_id": "unverified-goal-step-001",
            "event_type": "goal_step_completed",
            "observation_ids": [observation.json()["observation_id"]],
            "payload": {"goal_id": goal_id, "progress_delta": 0.25},
        },
    )
    assert response.status_code == 422
    assert "independently verified plan-execution result" in response.json()["detail"]

    with SessionLocal() as db:
        persisted_goal = db.get(GoalRecord, goal_id)
        assert persisted_goal.progress == 0.0
        assert persisted_goal.status == "active"


def test_fresh_high_confidence_observation_updates_only_the_identified_world_object():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "evidence-linked-room", "seed": 51, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    created = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={
            "kind": "prop", "name": "tracked-chair",
            "position": {"x": 1.0, "y": 0.0, "z": 2.0},
            "properties": {"semantic_label": "chair"},
        },
    )
    assert created.status_code == 200
    obj = created.json()
    assert obj["revision"] == 1
    assert obj["is_visible"] is True

    observed = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": obj["object_id"],
            "payload": {
                "source": "camera_frame",
                "world_update": {
                    "expected_revision": 1,
                    "confidence": 0.93,
                    "position": {"x": 1.5, "z": 2.25},
                    "is_visible": False,
                },
            },
        },
    )
    assert observed.status_code == 200, observed.text
    assert observed.json()["world_update"] == {
        "requested": True,
        "applied": True,
        "reason": "applied",
        "object_revision": 2,
    }

    world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    )
    tracked = next(item for item in world.json()["objects"] if item["object_id"] == obj["object_id"])
    assert tracked["revision"] == 2
    assert tracked["position"] == {"x": 1.5, "y": 0.0, "z": 2.25}
    assert tracked["is_visible"] is False
    assert tracked["last_observation_confidence"] == pytest.approx(0.93)
    assert tracked["last_observed_at"] is not None
    from app.ai.context import build_cognition_context
    with SessionLocal() as db:
        cognition = build_cognition_context(db, entity_id=entity_id, objective="Check current scene")
    context_object = next(
        item for item in cognition["simulation_world"]["objects"]
        if item["object_id"] == obj["object_id"]
    )
    assert context_object["revision"] == 2
    assert context_object["is_visible"] is False
    assert context_object["last_observation_confidence"] == pytest.approx(0.93)


def test_external_observation_id_is_idempotent_and_replays_original_result():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "idempotent-camera-frame", "seed": 57, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "idempotent-target", "position": {"x": 1.0}},
    ).json()
    payload = {
        "observation_type": "visual",
        "subject_object_id": obj["object_id"],
        "external_observation_id": "camera-01/frame-000042",
        "payload": {
            "source": "camera-01",
            "frame": 42,
            "world_update": {
                "expected_revision": 1,
                "confidence": 0.96,
                "position": {"x": 4.2},
            },
        },
    }

    first = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json=payload,
    )
    retry = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json=payload,
    )
    assert first.status_code == 200, first.text
    assert retry.status_code == 200, retry.text
    assert first.json()["duplicate"] is False
    assert retry.json()["duplicate"] is True
    assert retry.json()["observation_id"] == first.json()["observation_id"]
    assert retry.json()["world_update"] == first.json()["world_update"]

    world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    )
    tracked = next(item for item in world.json()["objects"] if item["object_id"] == obj["object_id"])
    assert tracked["revision"] == 2
    assert tracked["position"]["x"] == pytest.approx(4.2)
    assert len(world.json()["observations"]) == 1


def test_external_observation_id_rejects_reuse_with_different_content():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "observation-id-conflict", "seed": 58, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    base = {
        "observation_type": "visual",
        "external_observation_id": "camera-02/frame-000007",
        "payload": {"source": "camera-02", "frame": 7},
    }
    first = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json=base,
    )
    conflicting = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={**base, "payload": {"source": "camera-02", "frame": 8}},
    )
    assert first.status_code == 200, first.text
    assert conflicting.status_code == 409
    assert "different observation content" in conflicting.json()["detail"]

    world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    )
    assert len(world.json()["observations"]) == 1


def test_low_confidence_or_stale_revision_observation_is_recorded_but_not_applied():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "observation-gates", "seed": 52, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "uncertain-object", "position": {"x": 4.0}},
    ).json()

    low_confidence = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": obj["object_id"],
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.79,
                    "position": {"x": 99.0},
                },
            },
        },
    )
    assert low_confidence.status_code == 200
    assert low_confidence.json()["world_update"]["applied"] is False
    assert low_confidence.json()["world_update"]["reason"] == "confidence_below_update_threshold"

    first_update = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": obj["object_id"],
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.9,
                    "position": {"x": 5.0},
                },
            },
        },
    )
    assert first_update.status_code == 200
    stale_update = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": obj["object_id"],
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.99,
                    "position": {"x": 100.0},
                },
            },
        },
    )
    assert stale_update.status_code == 200
    assert stale_update.json()["world_update"]["applied"] is False
    assert stale_update.json()["world_update"]["reason"] == "stale_object_revision"
    assert stale_update.json()["world_update"]["object_revision"] == 2

    world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    )
    tracked = next(item for item in world.json()["objects"] if item["object_id"] == obj["object_id"])
    assert tracked["position"]["x"] == pytest.approx(5.0)
    assert tracked["revision"] == 2


def test_world_update_requires_explicit_same_simulation_subject():
    entity_id = create_life()
    other_entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "subject-ownership", "seed": 53, "world_state": {}},
    ).json()
    other_simulation = client.post(
        f"/api/v1/life/{other_entity_id}/simulations",
        json={"scene_name": "other-owner", "seed": 54, "world_state": {}},
    ).json()
    foreign_object = client.post(
        f"/api/v1/life/{other_entity_id}/simulations/{other_simulation['simulation_id']}/objects",
        json={"kind": "prop", "name": "foreign-object"},
    ).json()
    no_subject = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}/observations",
        json={
            "observation_type": "visual",
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.99,
                    "position": {"x": 10.0},
                },
            },
        },
    )
    assert no_subject.status_code == 422
    foreign_subject = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": foreign_object["object_id"],
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.99,
                    "position": {"x": 10.0},
                },
            },
        },
    )
    assert foreign_subject.status_code == 422


def test_stale_camera_observation_is_kept_as_history_without_moving_world_object():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "stale-camera-frame", "seed": 55, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "time-sensitive-object", "position": {"x": 2.0}},
    ).json()

    stale = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "visual",
            "subject_object_id": obj["object_id"],
            "observed_at": "2020-01-01T00:00:00Z",
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.99,
                    "position": {"x": 900.0},
                },
            },
        },
    )
    assert stale.status_code == 200
    assert stale.json()["world_update"]["applied"] is False
    assert stale.json()["world_update"]["reason"] == "observation_timestamp_outside_update_window"

    world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    )
    tracked = next(item for item in world.json()["objects"] if item["object_id"] == obj["object_id"])
    assert tracked["position"]["x"] == pytest.approx(2.0)
    assert tracked["revision"] == 1
    assert len(world.json()["observations"]) == 1


def test_null_or_unsupported_world_update_is_rejected():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "invalid-world-update", "seed": 56, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]

    null_update = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={"observation_type": "visual", "payload": {"world_update": None}},
    )
    assert null_update.status_code == 422

    unsupported = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/observations",
        json={
            "observation_type": "visual",
            "payload": {
                "world_update": {
                    "expected_revision": 1, "confidence": 0.99,
                    "position": {"x": 1.0}, "execute_command": "walk",
                },
            },
        },
    )
    assert unsupported.status_code == 422


def test_world_track_identity_persists_and_requires_three_misses_before_lost():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "track-lifecycle", "seed": 71, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "tracked-chair"},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks"
    base = {
        "object_id": obj["object_id"], "source_id": "camera-east",
        "track_id": "detector-track-17", "confidence": 0.95,
    }
    first = client.post(endpoint, json={**base, "frame_sequence": 1, "detection_state": "visible"})
    assert first.status_code == 200
    assert first.json()["status"] == "visible"
    assert first.json()["world_visibility_changed"] is False

    duplicate = client.post(endpoint, json={**base, "frame_sequence": 1, "detection_state": "visible"})
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True

    occluded = client.post(endpoint, json={**base, "frame_sequence": 2, "detection_state": "missing"})
    assert occluded.status_code == 200
    assert occluded.json()["status"] == "occluded"
    assert occluded.json()["consecutive_misses"] == 1
    assert occluded.json()["world_visibility_changed"] is False

    second_miss = client.post(endpoint, json={**base, "frame_sequence": 3, "detection_state": "missing"})
    assert second_miss.status_code == 200
    assert second_miss.json()["status"] == "occluded"

    lost = client.post(endpoint, json={**base, "frame_sequence": 4, "detection_state": "missing"})
    assert lost.status_code == 200
    assert lost.json()["status"] == "lost"
    assert lost.json()["world_visibility_changed"] is True

    world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    ).json()
    tracked_object = next(item for item in world["objects"] if item["object_id"] == obj["object_id"])
    assert tracked_object["is_visible"] is False
    assert tracked_object["revision"] == 2
    lost_track = next(item for item in world["tracks"] if item["track_id"] == "detector-track-17")
    assert lost_track["status"] == "lost"
    assert lost_track["consecutive_misses"] == 3
    assert lost_track["last_frame_sequence"] == 4

    recovered = client.post(endpoint, json={**base, "frame_sequence": 5, "detection_state": "visible"})
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "visible"
    assert recovered.json()["world_visibility_changed"] is True
    assert recovered.json()["world_object_revision"] == 3
    recovered_world = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    ).json()
    recovered_track = next(item for item in recovered_world["tracks"] if item["track_id"] == "detector-track-17")
    assert recovered_track["status"] == "visible"
    assert recovered_track["consecutive_misses"] == 0
    assert recovered_track["last_frame_sequence"] == 5


def test_world_object_visibility_aggregates_tracks_across_cameras():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "multi-camera-visibility", "seed": 74, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "shared-camera-target"},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks"
    east = {
        "object_id": obj["object_id"], "source_id": "camera-east",
        "track_id": "east-track-1", "confidence": 0.95,
    }
    west = {
        "object_id": obj["object_id"], "source_id": "camera-west",
        "track_id": "west-track-1", "confidence": 0.96,
    }

    east_seen = client.post(endpoint, json={**east, "frame_sequence": 1, "detection_state": "visible"})
    west_seen = client.post(endpoint, json={**west, "frame_sequence": 1, "detection_state": "visible"})
    assert east_seen.status_code == west_seen.status_code == 200
    assert east_seen.json()["active_track_count"] == 1
    assert west_seen.json()["active_track_count"] == 2

    # East loses the object for three consecutive frames; west still sees it.
    for sequence in (2, 3):
        response = client.post(endpoint, json={**east, "frame_sequence": sequence, "detection_state": "missing"})
        assert response.status_code == 200
        assert response.json()["status"] == "occluded"
        assert response.json()["world_visibility_changed"] is False
    east_lost = client.post(endpoint, json={**east, "frame_sequence": 4, "detection_state": "missing"})
    assert east_lost.status_code == 200
    assert east_lost.json()["status"] == "lost"
    assert east_lost.json()["active_track_count"] == 1
    assert east_lost.json()["visibility_evidence"] == "one_or_more_fresh_tracks"
    assert east_lost.json()["world_visibility_changed"] is False

    world = client.get(f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world").json()
    tracked_object = next(item for item in world["objects"] if item["object_id"] == obj["object_id"])
    assert tracked_object["is_visible"] is True
    assert tracked_object["revision"] == 1

    # Only after the west camera also crosses its lost threshold may the object disappear.
    for sequence in (2, 3):
        response = client.post(endpoint, json={**west, "frame_sequence": sequence, "detection_state": "missing"})
        assert response.status_code == 200
        assert response.json()["status"] == "occluded"
        assert response.json()["world_visibility_changed"] is False
    west_lost = client.post(endpoint, json={**west, "frame_sequence": 4, "detection_state": "missing"})
    assert west_lost.status_code == 200
    assert west_lost.json()["status"] == "lost"
    assert west_lost.json()["active_track_count"] == 0
    assert west_lost.json()["visibility_evidence"] == "all_tracks_lost_or_expired"
    assert west_lost.json()["world_visibility_changed"] is True

    world = client.get(f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world").json()
    tracked_object = next(item for item in world["objects"] if item["object_id"] == obj["object_id"])
    assert tracked_object["is_visible"] is False
    assert tracked_object["revision"] == 2

    # A camera reacquisition restores global visibility exactly once.
    recovered = client.post(endpoint, json={**east, "frame_sequence": 5, "detection_state": "visible"})
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "visible"
    assert recovered.json()["active_track_count"] == 1
    assert recovered.json()["world_visibility_changed"] is True
    assert recovered.json()["world_object_revision"] == 3


def test_stale_camera_track_expires_on_world_read_and_revision_changes_once():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "track-expiry", "seed": 75, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "expiring-target"},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks"
    created = client.post(endpoint, json={
        "object_id": obj["object_id"], "source_id": "camera-expiring",
        "track_id": "track-expiring", "frame_sequence": 1,
        "detection_state": "visible", "confidence": 0.95,
    })
    assert created.status_code == 200
    assert created.json()["active_track_count"] == 1

    # Simulate a silent camera disconnect without sending further frames.
    with SessionLocal() as db:
        track = db.scalar(select(WorldObjectTrackRecord).where(
            WorldObjectTrackRecord.simulation_id == simulation_id,
            WorldObjectTrackRecord.source_id == "camera-expiring",
        ))
        track.last_observed_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()

    world_url = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    first_read = client.get(world_url)
    assert first_read.status_code == 200
    tracked_object = next(item for item in first_read.json()["objects"] if item["object_id"] == obj["object_id"])
    track_state = next(item for item in first_read.json()["tracks"] if item["track_id"] == "track-expiring")
    assert tracked_object["is_visible"] is False
    assert tracked_object["revision"] == 2
    assert track_state["evidence_status"] == "expired"
    assert track_state["evidence_fresh"] is False
    assert track_state["evidence_ttl_seconds"] == 5.0

    # Reconciliation is idempotent and does not keep incrementing the revision.
    second_read = client.get(world_url)
    tracked_object = next(item for item in second_read.json()["objects"] if item["object_id"] == obj["object_id"])
    assert tracked_object["is_visible"] is False
    assert tracked_object["revision"] == 2


def test_fresh_camera_evidence_survives_another_camera_track_expiring():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "mixed-track-freshness", "seed": 76, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "mixed-freshness-target"},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks"
    for source, track_id in (("camera-old", "old-track"), ("camera-live", "live-track")):
        response = client.post(endpoint, json={
            "object_id": obj["object_id"], "source_id": source,
            "track_id": track_id, "frame_sequence": 1,
            "detection_state": "visible", "confidence": 0.95,
        })
        assert response.status_code == 200

    with SessionLocal() as db:
        old_track = db.scalar(select(WorldObjectTrackRecord).where(
            WorldObjectTrackRecord.simulation_id == simulation_id,
            WorldObjectTrackRecord.source_id == "camera-old",
        ))
        old_track.last_observed_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()

    snapshot = client.get(f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world").json()
    tracked_object = next(item for item in snapshot["objects"] if item["object_id"] == obj["object_id"])
    track_states = {item["source_id"]: item for item in snapshot["tracks"]}
    assert tracked_object["is_visible"] is True
    assert tracked_object["revision"] == 1
    assert track_states["camera-old"]["evidence_status"] == "expired"
    assert track_states["camera-live"]["evidence_status"] == "fresh"


def test_world_track_rejects_reused_sequence_rebinding_and_out_of_order_frames():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "track-sequence", "seed": 72, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "track-target"},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks"
    base = {
        "object_id": obj["object_id"], "source_id": "camera-west",
        "track_id": "track-9", "confidence": 0.9,
    }
    assert client.post(endpoint, json={**base, "frame_sequence": 10, "detection_state": "visible"}).status_code == 200
    conflict = client.post(endpoint, json={**base, "frame_sequence": 10, "detection_state": "occluded"})
    assert conflict.status_code == 409
    old = client.post(endpoint, json={**base, "frame_sequence": 9, "detection_state": "visible"})
    assert old.status_code == 409
    other_object = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "other-target"},
    ).json()
    rebound = client.post(endpoint, json={
        **base, "object_id": other_object["object_id"],
        "frame_sequence": 11, "detection_state": "visible",
    })
    assert rebound.status_code == 409


def test_world_track_requires_valid_confidence_and_timezone_aware_time():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "track-validation", "seed": 73, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "validation-target"},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks"
    base = {
        "object_id": obj["object_id"], "source_id": "camera-validation",
        "track_id": "track-validation", "frame_sequence": 1,
        "detection_state": "visible",
    }
    low = client.post(endpoint, json={**base, "confidence": 0.7})
    assert low.status_code == 422
    boolean = client.post(endpoint, json={**base, "confidence": True})
    assert boolean.status_code == 422
    naive = client.post(endpoint, json={**base, "confidence": 0.95, "observed_at": "2026-12-29T12:00:00"})
    assert naive.status_code == 422


def test_camera_heartbeat_marks_source_online_then_offline_after_ttl():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "camera-heartbeat", "seed": 81, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/heartbeat"

    first = client.post(endpoint, json={"source_id": "camera-heartbeat-1"})
    assert first.status_code == 200
    assert first.json()["status"] == "online"
    assert first.json()["offline_after_seconds"] == 15.0

    with SessionLocal() as db:
        record = db.scalar(select(CameraSourceHeartbeatRecord).where(
            CameraSourceHeartbeatRecord.simulation_id == simulation_id,
            CameraSourceHeartbeatRecord.source_id == "camera-heartbeat-1",
        ))
        record.last_heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=20)
        db.commit()

    snapshot = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    )
    assert snapshot.status_code == 200
    source = next(item for item in snapshot.json()["camera_sources"] if item["source_id"] == "camera-heartbeat-1")
    assert source["status"] == "offline"
    assert source["is_online"] is False
    assert source["offline_after_seconds"] == 15.0


def test_track_updates_refresh_camera_heartbeat():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "track-refresh-heartbeat", "seed": 82, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "heartbeat-target"},
    ).json()
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks",
        json={
            "object_id": obj["object_id"], "source_id": "camera-track-refresh",
            "track_id": "track-heartbeat", "frame_sequence": 1,
            "detection_state": "visible", "confidence": 0.95,
        },
    )
    assert response.status_code == 200
    with SessionLocal() as db:
        heartbeat = db.scalar(select(CameraSourceHeartbeatRecord).where(
            CameraSourceHeartbeatRecord.simulation_id == simulation_id,
            CameraSourceHeartbeatRecord.source_id == "camera-track-refresh",
        ))
        assert heartbeat is not None
        assert (datetime.now(timezone.utc) - heartbeat.last_heartbeat_at.replace(tzinfo=timezone.utc)).total_seconds() < 5


def _complete_camera_clock_sync(entity_id, simulation_id, source_id, *, client_offset_ms=250.0, network_delay_ms=20.0):
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/clock-sync"
    begin = client.post(f"{endpoint}/begin", json={"source_id": source_id})
    assert begin.status_code == 200
    data = begin.json()
    server_received = datetime.fromisoformat(data["server_received_at"].replace("Z", "+00:00"))
    server_sent = datetime.fromisoformat(data["server_sent_at"].replace("Z", "+00:00"))
    offset = timedelta(milliseconds=client_offset_ms)
    half_delay = timedelta(milliseconds=network_delay_ms / 2.0)
    client_sent = server_received + offset - half_delay
    client_received = server_sent + offset + half_delay
    complete = client.post(f"{endpoint}/complete", json={
        "source_id": source_id, "sync_id": data["sync_id"],
        "client_sent_at": client_sent.isoformat(),
        "client_received_at": client_received.isoformat(),
    })
    return data, complete


def test_camera_clock_sync_measures_offset_and_exposes_status():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "camera-clock-sync", "seed": 83, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    begin, complete = _complete_camera_clock_sync(
        entity_id, simulation_id, "clock-camera-1", client_offset_ms=250.0, network_delay_ms=20.0,
    )
    assert complete.status_code == 200, complete.text
    result = complete.json()
    assert result["status"] == "synchronized"
    assert result["clock_offset_ms"] == pytest.approx(-250.0, abs=1.0)
    assert result["round_trip_ms"] == pytest.approx(20.0, abs=1.0)
    snapshot = client.get(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/world"
    ).json()
    source = next(item for item in snapshot["camera_sources"] if item["source_id"] == "clock-camera-1")
    assert source["clock_sync"]["status"] == "synchronized"
    assert source["clock_sync"]["sync_id"] == begin["sync_id"]


def test_camera_clock_sync_aligns_track_capture_time_to_server_clock():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "camera-clock-track-alignment", "seed": 84, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    obj = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "prop", "name": "clock-alignment-target"},
    ).json()
    begin, complete = _complete_camera_clock_sync(
        entity_id, simulation_id, "clock-camera-2", client_offset_ms=250.0, network_delay_ms=20.0,
    )
    assert complete.status_code == 200, complete.text
    client_capture_time = datetime.now(timezone.utc) + timedelta(milliseconds=250)
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks",
        json={
            "object_id": obj["object_id"], "source_id": "clock-camera-2",
            "track_id": "clock-track-1", "frame_sequence": 1,
            "detection_state": "visible", "confidence": 0.95,
            "observed_at": client_capture_time.isoformat(),
            "clock_sync_id": begin["sync_id"],
        },
    )
    assert response.status_code == 200, response.text
    alignment = response.json()["timestamp_alignment"]
    assert alignment["status"] == "synchronized"
    assert alignment["applied_offset_ms"] == pytest.approx(-250.0, abs=1.0)


def test_camera_clock_sync_rejects_superseded_exchange():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "camera-clock-superseded", "seed": 86, "world_state": {}},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}/cameras/clock-sync"
    first = client.post(f"{endpoint}/begin", json={"source_id": "clock-camera-superseded"}).json()
    second = client.post(f"{endpoint}/begin", json={"source_id": "clock-camera-superseded"}).json()
    first_received = datetime.fromisoformat(first["server_received_at"].replace("Z", "+00:00"))
    first_sent = datetime.fromisoformat(first["server_sent_at"].replace("Z", "+00:00"))
    offset = timedelta(milliseconds=100)
    stale_complete = client.post(f"{endpoint}/complete", json={
        "source_id": "clock-camera-superseded", "sync_id": first["sync_id"],
        "client_sent_at": (first_received + offset).isoformat(),
        "client_received_at": (first_sent + offset + timedelta(milliseconds=20)).isoformat(),
    })
    assert stale_complete.status_code == 409
    assert "superseded" in stale_complete.json()["detail"]


def test_camera_clock_sync_rejects_expired_exchange():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "camera-clock-expired", "seed": 87, "world_state": {}},
    ).json()
    simulation_id = simulation["simulation_id"]
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/clock-sync"
    begin = client.post(f"{endpoint}/begin", json={"source_id": "clock-camera-expired"}).json()
    with SessionLocal() as db:
        record = db.scalar(select(CameraSourceHeartbeatRecord).where(
            CameraSourceHeartbeatRecord.simulation_id == simulation_id,
            CameraSourceHeartbeatRecord.source_id == "clock-camera-expired",
        ))
        record.pending_server_received_at = datetime.now(timezone.utc) - timedelta(seconds=31)
        db.commit()
    server_received = datetime.fromisoformat(begin["server_received_at"].replace("Z", "+00:00"))
    server_sent = datetime.fromisoformat(begin["server_sent_at"].replace("Z", "+00:00"))
    response = client.post(f"{endpoint}/complete", json={
        "source_id": "clock-camera-expired", "sync_id": begin["sync_id"],
        "client_sent_at": server_received.isoformat(),
        "client_received_at": (server_sent + timedelta(milliseconds=20)).isoformat(),
    })
    assert response.status_code == 409
    assert "expired" in response.json()["detail"]


def test_camera_clock_sync_rejects_excessive_network_delay():
    entity_id = create_life()
    simulation = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "camera-clock-delay", "seed": 85, "world_state": {}},
    ).json()
    endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}/cameras/clock-sync"
    begin = client.post(f"{endpoint}/begin", json={"source_id": "clock-camera-delay"}).json()
    server_received = datetime.fromisoformat(begin["server_received_at"].replace("Z", "+00:00"))
    server_sent = datetime.fromisoformat(begin["server_sent_at"].replace("Z", "+00:00"))
    client_sent = server_received
    client_received = server_sent + timedelta(seconds=3)
    response = client.post(f"{endpoint}/complete", json={
        "source_id": "clock-camera-delay", "sync_id": begin["sync_id"],
        "client_sent_at": client_sent.isoformat(),
        "client_received_at": client_received.isoformat(),
    })
    assert response.status_code == 422
    assert "network delay" in response.json()["detail"]


def test_multi_camera_triangulation_estimates_synthetic_landmark_without_mutating_world():
    entity_id = create_life()
    simulation = make_simulation(entity_id)
    simulation_id = simulation["simulation_id"]
    calibration_endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/calibration"
    sources = [
        ("tri-front", [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], {"u": 50.0, "v": 50.0}),
        ("tri-side", [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], {"u": 30.0, "v": 50.0}),
    ]
    syncs = {}
    for source_id, camera_to_world, _pixel in sources:
        calibration = client.post(calibration_endpoint, json={
            "source_id": source_id, "expected_revision": 0,
            "image_width": 100, "image_height": 100,
            "intrinsics": {"fx": 100, "fy": 100, "cx": 50, "cy": 50},
            "camera_to_world": camera_to_world,
        })
        assert calibration.status_code == 200, calibration.text
        _begin, complete = _complete_camera_clock_sync(
            entity_id, simulation_id, source_id, client_offset_ms=250, network_delay_ms=10,
        )
        assert complete.status_code == 200, complete.text
        syncs[source_id] = complete.json()["sync_id"]
    observed_at = datetime.now(timezone.utc) + timedelta(milliseconds=250)
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/triangulate",
        json={
            "landmark_id": "left_shoulder",
            "observations": [
                {
                    "source_id": source_id, "calibration_revision": 1,
                    "clock_sync_id": syncs[source_id], "observed_at": observed_at.isoformat(),
                    "observed_pixel": pixel,
                }
                for source_id, _matrix, pixel in sources
            ],
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "estimated_unverified"
    assert result["triangulated_point"]["x"] == pytest.approx(0.0, abs=1e-5)
    assert result["triangulated_point"]["y"] == pytest.approx(0.0, abs=1e-5)
    assert result["triangulated_point"]["z"] == pytest.approx(5.0, abs=1e-4)
    assert result["triangulation_performed"] is True
    assert result["physical_calibration_verified"] is False
    assert result["world_state_updated"] is False


def test_multi_camera_triangulation_rejects_insufficient_parallax():
    entity_id = create_life()
    simulation_id = make_simulation(entity_id)["simulation_id"]
    calibration_endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/calibration"
    sources = [
        ("parallel-a", [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], {"u": 50.0, "v": 50.0}),
        ("parallel-b", [[1, 0, 0, 0.001], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], {"u": 49.98, "v": 50.0}),
    ]
    syncs = {}
    for source_id, matrix, _pixel in sources:
        response = client.post(calibration_endpoint, json={
            "source_id": source_id, "expected_revision": 0,
            "image_width": 100, "image_height": 100,
            "intrinsics": {"fx": 100, "fy": 100, "cx": 50, "cy": 50},
            "camera_to_world": matrix,
        })
        assert response.status_code == 200, response.text
        _begin, complete = _complete_camera_clock_sync(entity_id, simulation_id, source_id, network_delay_ms=10)
        assert complete.status_code == 200, complete.text
        syncs[source_id] = complete.json()["sync_id"]
    observed_at = datetime.now(timezone.utc) + timedelta(milliseconds=250)
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/triangulate",
        json={
            "landmark_id": "nose",
            "observations": [
                {
                    "source_id": source_id, "calibration_revision": 1,
                    "clock_sync_id": syncs[source_id], "observed_at": observed_at.isoformat(),
                    "observed_pixel": pixel,
                }
                for source_id, _matrix, pixel in sources
            ],
        },
    )
    assert response.status_code == 422
    assert "parallax" in response.json()["detail"].lower()


def test_multi_camera_triangulation_rejects_excessive_clock_uncertainty():
    entity_id = create_life()
    simulation_id = make_simulation(entity_id)["simulation_id"]
    calibration_endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/calibration"
    sources = [
        ("uncertainty-a", [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], {"u": 50.0, "v": 50.0}),
        ("uncertainty-b", [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], {"u": 30.0, "v": 50.0}),
    ]
    syncs = {}
    for source_id, matrix, _pixel in sources:
        response = client.post(calibration_endpoint, json={
            "source_id": source_id, "expected_revision": 0,
            "image_width": 100, "image_height": 100,
            "intrinsics": {"fx": 100, "fy": 100, "cx": 50, "cy": 50},
            "camera_to_world": matrix,
        })
        assert response.status_code == 200, response.text
        _begin, complete = _complete_camera_clock_sync(
            entity_id, simulation_id, source_id, client_offset_ms=250, network_delay_ms=80,
        )
        assert complete.status_code == 200, complete.text
        syncs[source_id] = complete.json()["sync_id"]
    observed_at = datetime.now(timezone.utc) + timedelta(milliseconds=250)
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/triangulate",
        json={
            "landmark_id": "left_knee",
            "observations": [
                {
                    "source_id": source_id, "calibration_revision": 1,
                    "clock_sync_id": syncs[source_id], "observed_at": observed_at.isoformat(),
                    "observed_pixel": pixel,
                }
                for source_id, _matrix, pixel in sources
            ],
        },
    )
    assert response.status_code == 409
    assert "clock uncertainty" in response.json()["detail"].lower()


def test_multi_camera_triangulation_rejects_stale_calibration_revision():
    entity_id = create_life()
    simulation_id = make_simulation(entity_id)["simulation_id"]
    calibration_endpoint = f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/calibration"
    sources = [
        ("revision-a", [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]),
        ("revision-b", [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]),
    ]
    syncs = {}
    for source_id, matrix in sources:
        response = client.post(calibration_endpoint, json={
            "source_id": source_id, "expected_revision": 0,
            "image_width": 100, "image_height": 100,
            "intrinsics": {"fx": 100, "fy": 100, "cx": 50, "cy": 50},
            "camera_to_world": matrix,
        })
        assert response.status_code == 200, response.text
        _begin, complete = _complete_camera_clock_sync(entity_id, simulation_id, source_id, network_delay_ms=10)
        assert complete.status_code == 200, complete.text
        syncs[source_id] = complete.json()["sync_id"]
    observed_at = datetime.now(timezone.utc) + timedelta(milliseconds=250)
    response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/triangulate",
        json={
            "landmark_id": "right_hip",
            "observations": [
                {
                    "source_id": source_id, "calibration_revision": 99 if index == 0 else 1,
                    "clock_sync_id": syncs[source_id], "observed_at": observed_at.isoformat(),
                    "observed_pixel": {"u": 50 if index == 0 else 30, "v": 50},
                }
                for index, (source_id, _matrix) in enumerate(sources)
            ],
        },
    )
    assert response.status_code == 409
    assert "calibration revision" in response.json()["detail"]


def test_camera_calibration_is_versioned_and_exposed_in_world_snapshot():
    identity=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
    entity_id=create_life()
    simulation=make_simulation(entity_id)
    sid=simulation["simulation_id"]
    endpoint=f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/calibration"
    payload={"source_id":"camera-front","expected_revision":0,"image_width":1280,"image_height":720,"intrinsics":{"fx":800,"fy":800,"cx":640,"cy":360},"camera_to_world":identity}
    created=client.post(endpoint,json=payload)
    assert created.status_code==200,created.text
    assert created.json()["revision"]==1 and created.json()["physical_calibration_verified"] is False
    assert client.post(endpoint,json=payload).status_code==409
    updated=client.post(endpoint,json={**payload,"expected_revision":1,"camera_to_world":[[1,0,0,1],[0,1,0,0],[0,0,1,0],[0,0,0,1]]})
    assert updated.status_code==200 and updated.json()["revision"]==2
    world=client.get(f"/api/v1/life/{entity_id}/simulations/{sid}/world").json()
    camera=next(item for item in world["cameras"] if item["source_id"]=="camera-front")
    assert camera["revision"]==2 and camera["physical_calibration_verified"] is False


def test_camera_calibration_rejects_reflection_bad_distortion_and_unknown_fields():
    identity=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
    entity_id=create_life()
    sid=make_simulation(entity_id)["simulation_id"]
    endpoint=f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/calibration"
    base={"source_id":"camera-invalid","expected_revision":0,"image_width":640,"image_height":480,"intrinsics":{"fx":500,"fy":500,"cx":320,"cy":240},"camera_to_world":identity}
    assert client.post(endpoint,json={**base,"camera_to_world":[[-1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]}).status_code==422
    assert client.post(endpoint,json={**base,"distortion_model":"brown_conrady","distortion_coefficients":[0.1]}).status_code==422
    assert client.post(endpoint,json={**base,"execute_command":"walk"}).status_code==422


def test_world_point_projects_into_multiple_camera_frames_without_claiming_triangulation():
    entity_id=create_life()
    sid=make_simulation(entity_id)["simulation_id"]
    endpoint=f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/calibration"
    base={"expected_revision":0,"image_width":100,"image_height":100,"intrinsics":{"fx":100,"fy":100,"cx":50,"cy":50}}
    for source_id,translation in [("front",[0,0,0]),("side",[1,0,0])]:
        matrix=[[1,0,0,translation[0]],[0,1,0,translation[1]],[0,0,1,translation[2]],[0,0,0,1]]
        response=client.post(endpoint,json={**base,"source_id":source_id,"camera_to_world":matrix})
        assert response.status_code==200,response.text
    result=client.post(
        f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/project-world-point",
        json={"world_point":{"x":0,"y":0,"z":5}},
    )
    assert result.status_code==200,result.text
    body=result.json()
    assert body["projection_count"]==2
    assert body["triangulation_performed"] is False
    by_source={item["source_id"]:item for item in body["projections"]}
    assert by_source["front"]["projection"]["u"]==pytest.approx(50)
    assert by_source["side"]["projection"]["u"]==pytest.approx(30)
    assert all(item["in_frame"] for item in body["projections"])
    assert all(item["physical_calibration_verified"] is False for item in body["projections"])


def test_world_point_projection_rejects_unknown_fields_and_unowned_simulation():
    entity_id=create_life()
    sid=make_simulation(entity_id)["simulation_id"]
    endpoint=f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/project-world-point"
    assert client.post(endpoint,json={"world_point":{"x":0,"y":0,"z":2},"execute_command":"walk"}).status_code==422
    other=create_life()
    assert client.post(f"/api/v1/life/{other}/simulations/{sid}/cameras/project-world-point",json={"world_point":{"x":0,"y":0,"z":2}}).status_code==404


def test_camera_quality_endpoint_is_revision_bound_and_read_only():
    identity=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
    entity_id=create_life()
    sid=make_simulation(entity_id)["simulation_id"]
    calibration=f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/calibration"
    created=client.post(calibration,json={"source_id":"quality-cam","expected_revision":0,"image_width":100,"image_height":100,"intrinsics":{"fx":100,"fy":100,"cx":50,"cy":50},"camera_to_world":identity})
    assert created.status_code==200
    samples=[
        {"world_point":{"x":0,"y":0,"z":5},"observed_pixel":{"u":50,"v":50}},
        {"world_point":{"x":1,"y":0,"z":5},"observed_pixel":{"u":70,"v":50}},
        {"world_point":{"x":0,"y":1,"z":5},"observed_pixel":{"u":50,"v":70}},
        {"world_point":{"x":-1,"y":0,"z":5},"observed_pixel":{"u":30,"v":50}},
    ]
    endpoint=f"/api/v1/life/{entity_id}/simulations/{sid}/cameras/quality-cam/quality"
    result=client.post(endpoint,json={"source_id":"quality-cam","expected_revision":1,"samples":samples})
    assert result.status_code==200,result.text
    assert result.json()["quality_status"]=="pass"
    assert result.json()["physical_calibration_verified"] is False
    # Successful quality evaluation is read-only: the calibration remains revision 1.
    world=client.get(f"/api/v1/life/{entity_id}/simulations/{sid}/world").json()
    camera=next(item for item in world["cameras"] if item["source_id"]=="quality-cam")
    assert camera["revision"]==1 and camera["calibration_status"]=="geometry_validated_unverified"
    # Advance the calibration explicitly, then ensure the old quality request conflicts.
    updated=client.post(calibration,json={"source_id":"quality-cam","expected_revision":1,"image_width":100,"image_height":100,"intrinsics":{"fx":100,"fy":100,"cx":50,"cy":50},"camera_to_world":identity})
    assert updated.status_code==200 and updated.json()["revision"]==2
    assert client.post(endpoint,json={"source_id":"quality-cam","expected_revision":1,"samples":samples}).status_code==409
    assert client.post(endpoint,json={"source_id":"quality-cam","expected_revision":2,"samples":samples,"unknown":True}).status_code==422



def test_latest_camera_pose_landmark_endpoint_selects_and_triangulates_saved_frames():
    from app.ai.camera_geometry import project_world_point_to_camera_pixel

    entity_id = create_life()
    sim = make_simulation(entity_id)
    now = datetime.now(timezone.utc)
    frame_time = now - timedelta(seconds=0.25)
    slot_ms = int(frame_time.timestamp() * 1000) // 500 * 500
    point = {"x": 0.25, "y": -0.15, "z": 5.0}
    intrinsics = {"fx": 900.0, "fy": 900.0, "cx": 640.0, "cy": 360.0}
    transforms = [
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
        [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    ]
    with SessionLocal() as db:
        for index, transform in enumerate(transforms):
            source_id = f"pose-camera-{index}"
            sync_id = f"pose-sync-{index}"
            pixel = project_world_point_to_camera_pixel(
                point, intrinsics=intrinsics, camera_to_world=transform,
            )
            db.add(CameraSourceHeartbeatRecord(
                heartbeat_id=f"pose-heartbeat-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                source_id=source_id, last_heartbeat_at=now,
                last_sync_id=sync_id, clock_offset_ms=0.0,
                clock_round_trip_ms=1.0, clock_synced_at=now,
                created_at=now, updated_at=now,
            ))
            db.add(CameraCalibrationRecord(
                camera_id=f"pose-calibration-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                source_id=source_id, revision=1,
                image_width=1280, image_height=720, intrinsics=intrinsics,
                camera_to_world=transform, distortion_model="none",
                distortion_coefficients=[],
                calibration_status="geometry_validated_unverified",
                created_at=now - timedelta(minutes=1),
                updated_at=now - timedelta(minutes=1),
            ))
            db.add(WorldObservationRecord(
                observation_id=f"pose-observation-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                subject_object_id=None, observation_type="visual",
                external_observation_id=f"{source_id}:1",
                request_sha256=None,
                payload={
                    "schema": "my-digital-life.pose-landmarks-2d.v1",
                    "source_id": source_id, "frame_sequence": 1,
                    "clock_sync_id": sync_id, "capture_slot_ms": slot_ms,
                    "source_clock_observed_at": frame_time.isoformat(),
                    "frame_timestamp_basis": "video_frame_capture_time",
                    "image_width": 1280, "image_height": 720,
                    "landmarks": [{
                        "index": 0, "key": "nose",
                        "x_px": pixel["u"], "y_px": pixel["v"],
                        "visibility": 0.99, "presence": 0.99,
                    }],
                },
                world_update_result=None, observed_at=frame_time,
                created_at=now,
            ))
        db.commit()

    response = client.get(
        f"/api/v1/life/{entity_id}/simulations/{sim['simulation_id']}/cameras/pose-landmarks/nose/latest"
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "estimated_unverified"
    assert result["triangulation_performed"] is True
    assert result["world_state_updated"] is False
    assert result["camera_count"] == 2
    assert result["triangulated_point"]["x"] == pytest.approx(point["x"], abs=1e-4)
    assert result["triangulated_point"]["y"] == pytest.approx(point["y"], abs=1e-4)
    assert result["triangulated_point"]["z"] == pytest.approx(point["z"], abs=1e-3)



def test_latest_camera_pose_skeleton_endpoint_returns_partial_3d_pose_without_world_mutation():
    from app.ai.camera_geometry import project_world_point_to_camera_pixel

    entity_id = create_life()
    sim = make_simulation(entity_id)
    now = datetime.now(timezone.utc)
    frame_time = now - timedelta(seconds=0.25)
    slot_ms = int(frame_time.timestamp() * 1000) // 500 * 500
    intrinsics = {"fx": 900.0, "fy": 900.0, "cx": 640.0, "cy": 360.0}
    transforms = [
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
        [[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    ]
    points = {
        "nose": {"x": 0.25, "y": -0.15, "z": 5.0},
        "left_shoulder": {"x": -0.2, "y": -0.4, "z": 5.1},
        "right_shoulder": {"x": 0.7, "y": -0.4, "z": 5.1},
        "left_hip": {"x": -0.1, "y": 0.5, "z": 5.0},
        "right_hip": {"x": 0.6, "y": 0.5, "z": 5.0},
    }
    with SessionLocal() as db:
        for index, transform in enumerate(transforms):
            source_id, sync_id = f"skeleton-camera-{index}", f"skeleton-sync-{index}"
            db.add(CameraSourceHeartbeatRecord(
                heartbeat_id=f"skeleton-heartbeat-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                source_id=source_id, last_heartbeat_at=now,
                last_sync_id=sync_id, clock_offset_ms=0.0,
                clock_round_trip_ms=1.0, clock_synced_at=now,
                created_at=now, updated_at=now,
            ))
            db.add(CameraCalibrationRecord(
                camera_id=f"skeleton-calibration-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                source_id=source_id, revision=1,
                image_width=1280, image_height=720, intrinsics=intrinsics,
                camera_to_world=transform, distortion_model="none",
                distortion_coefficients=[],
                calibration_status="geometry_validated_unverified",
                created_at=now - timedelta(minutes=1), updated_at=now - timedelta(minutes=1),
            ))
            landmarks = []
            for landmark_id, point in points.items():
                pixel = project_world_point_to_camera_pixel(point, intrinsics=intrinsics, camera_to_world=transform)
                landmarks.append({
                    "key": landmark_id, "x_px": pixel["u"], "y_px": pixel["v"],
                    "visibility": 0.99, "presence": 0.99,
                })
            db.add(WorldObservationRecord(
                observation_id=f"skeleton-observation-{index}",
                simulation_id=sim["simulation_id"], entity_id=entity_id,
                subject_object_id=None, observation_type="visual",
                external_observation_id=f"{source_id}:1", request_sha256=None,
                payload={
                    "schema": "my-digital-life.pose-landmarks-2d.v1",
                    "source_id": source_id, "frame_sequence": 1,
                    "clock_sync_id": sync_id, "capture_slot_ms": slot_ms,
                    "source_clock_observed_at": frame_time.isoformat(),
                    "frame_timestamp_basis": "video_frame_capture_time",
                    "image_width": 1280, "image_height": 720,
                    "landmarks": landmarks,
                },
                world_update_result=None, observed_at=frame_time, created_at=now,
            ))
        db.commit()
    response = client.get(
        f"/api/v1/life/{entity_id}/simulations/{sim['simulation_id']}/cameras/pose-skeleton/latest"
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "estimated_unverified"
    assert result["landmark_count"] == 5
    assert result["world_state_updated"] is False
    assert result["landmarks"]["nose"]["position_m"]["x"] == pytest.approx(0.25, abs=1e-4)
