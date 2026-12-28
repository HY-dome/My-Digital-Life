import math
from sqlalchemy import select
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.ai.body_kinematics import BodyKinematicsError, _finite_vector, _normalize_quaternion, _validated_hierarchy, apply_body_pose, register_body_rig, register_mhr_body_rig
from app.ai import joint_dynamics
from app.ai.joint_dynamics import JointDynamicsError, _triple, configure_joint_dynamics, step_body_control, step_joint_dynamics
from app.ai.muscle_dynamics import MuscleDynamicsError, _bounded_number, _vector, configure_muscle_profile, step_muscle_activation, _estimate_geometric_moment_arm, _estimate_polyline_geometric_moment_arm, _estimate_profile_geometric_moment_arm, _force_velocity_factor, _joint_moves_with_target
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import SessionLocal
from app.main import app
from app.models import BodyPoseRecord, BodyRigRecord, JointDynamicsFrameRecord, MuscleActivationFrameRecord, MuscleProfileRecord


client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def make_rig(entity_id):
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="joint-dynamics-test",
            seed=43, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="joint-dynamics-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "upper_arm", "parent_index": 0,
                 "local_position_m": [0, 1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        return simulation, rig


def test_body_control_converts_muscle_excitation_into_bounded_joint_motion():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="elbow_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1], activation_tau_s=0.04,
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"elbow_flexor": 1.0},
            delta_seconds=0.05,
        )
        muscle_frame = db.query(MuscleActivationFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
        ).one()
        joint_frame = db.query(JointDynamicsFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
        ).one()
        latest_pose = db.query(BodyPoseRecord).filter_by(
            rig_id=rig["rig_id"],
        ).order_by(BodyPoseRecord.revision.desc()).first()

    muscle = result["muscle_state"]["muscles"][0]
    joint = result["joint_state"]["joint_states"][0]
    assert result["control_status"] == "sandbox_only"
    assert muscle["activation"] == pytest.approx(1 - math.exp(-0.05 / 0.04))
    assert muscle["force_n"] > 0
    assert muscle["torque_nm"] > 0
    assert joint["applied_torque_nm"][2] == pytest.approx(muscle["torque_nm"])
    assert joint["angular_velocity_xyz_rad_s"][2] > 0
    assert joint["angle_xyz_rad"][2] > 0
    assert muscle_frame.activation == pytest.approx(muscle["activation"])
    assert joint_frame.angle_xyz_rad[2] == pytest.approx(joint["angle_xyz_rad"][2])
    assert latest_pose.revision == result["joint_state"]["body_pose_revision"]
    assert latest_pose.global_transforms[1]["global_rotation_xyzw"] != [0.0, 0.0, 0.0, 1.0]


def test_127_joint_mhr_rig_receives_muscle_torque_and_persists_changed_pose():
    """验证 127 关节 MHR 骨架进入肌肉—关节—姿态链；不代表真实权重校准。"""
    entity_id = create_life()
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="mhr-127-muscle-integration",
            seed=127, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="mhr-127-body",
        )
        skeleton = {
            "space": "global",
            "coordinate_units": "meters",
            "quaternion_order": "xyzw",
            "scale_semantics": "uniform_multiplicative",
            "joint_count": 127,
            "joints": [
                {
                    "index": index,
                    "name": "mhr_root" if index == 0 else ("mhr_joint_1" if index == 1 else f"mhr_joint_{index}"),
                    "parent_index": -1 if index == 0 else (index - 1) // 2,
                    "global_position_m": [
                        index * 0.001,
                        (index.bit_length() - 1) * 0.01,
                        0.0,
                    ],
                    "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                    "global_scale": 1.0,
                }
                for index in range(127)
            ],
        }
        rig = register_mhr_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], skeleton=skeleton,
        )
        persisted_rig = db.get(BodyRigRecord, rig["rig_id"])
        assert persisted_rig is not None
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="mhr_test_flexor",
            origin_joint="mhr_root", insertion_joint="mhr_joint_1",
            target_joint="mhr_joint_1", max_isometric_force_n=100,
            optimal_fiber_length_m=0.01, tendon_slack_length_m=0.0,
            pennation_angle_rad=0.0, moment_arm_m=0.05,
            torque_axis_xyz=[0.0, 0.0, 1.0], activation_tau_s=0.04,
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="mhr_joint_1",
            inertia_kg_m2=[1.0, 1.0, 1.0], damping_nm_s_rad=[0.0, 0.0, 0.0],
            max_torque_nm=[10.0, 10.0, 10.0], max_speed_rad_s=[10.0, 10.0, 10.0],
        )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"mhr_test_flexor": 1.0},
            delta_seconds=0.05,
        )
        persisted = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.entity_id == entity_id,
            BodyPoseRecord.simulation_id == simulation["simulation_id"],
            BodyPoseRecord.rig_id == rig["rig_id"],
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))

    muscle = result["muscle_state"]["muscles"][0]
    joint = result["joint_state"]["joint_states"][0]
    assert rig["joint_count"] == 127
    assert persisted_rig.hierarchy[1]["parent_index"] == 0
    assert persisted_rig.hierarchy[2]["parent_index"] == 0
    assert persisted_rig.hierarchy[3]["parent_index"] == 1
    assert persisted is not None
    assert len(persisted.applied_local_transforms) == 127
    assert len(persisted.global_transforms) == 127
    assert muscle["force_n"] > 0
    assert joint["applied_torque_nm"][2] > 0
    assert joint["angle_xyz_rad"][2] > 0
    assert persisted.global_transforms[1]["global_rotation_xyzw"] != [0.0, 0.0, 0.0, 1.0]
    assert result["control_status"] == "sandbox_only"


def test_geometric_moment_arm_mode_drives_torque_from_current_pose():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configured = configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="geometry_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1],
            origin_offset_m=[0, 0, 0], insertion_offset_m=[1, 0, 0],
            moment_arm_mode="geometric",
        )
        result = step_muscle_activation(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"geometry_flexor": 1.0},
            delta_seconds=0.05,
        )

    muscle = result["muscles"][0]
    assert configured["moment_arm_mode"] == "geometric"
    assert muscle["moment_arm_mode"] == "geometric"
    assert abs(muscle["moment_arm_m"]) > 0.1
    assert muscle["torque_nm"] == pytest.approx(
        muscle["force_n"] * muscle["moment_arm_m"]
    )



def test_muscle_profile_rejects_unknown_moment_arm_mode():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="moment_arm_mode must be fixed or geometric"):
            configure_muscle_profile(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], name="invalid_mode",
                origin_joint="root", insertion_joint="upper_arm",
                target_joint="upper_arm", max_isometric_force_n=100,
                optimal_fiber_length_m=1, tendon_slack_length_m=0,
                pennation_angle_rad=0, moment_arm_m=0.05,
                torque_axis_xyz=[0, 0, 1], moment_arm_mode="automatic",
            )

def test_fixed_moment_arm_mode_remains_backward_compatible():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        result = configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="legacy_fixed",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1],
        )
        assert result["moment_arm_mode"] == "fixed"
        profile = db.query(MuscleProfileRecord).filter_by(
            rig_id=rig["rig_id"], name="legacy_fixed",
        ).one()
        assert profile.moment_arm_mode == "fixed"


def test_muscle_profile_persists_valid_guide_points():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    guides = [{"joint_name": "root", "offset_m": [0.5, 0.0, 0.0]}]
    with SessionLocal() as db:
        result = configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="guided_path",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1], via_points=guides,
        )
        profile = db.query(MuscleProfileRecord).filter_by(
            rig_id=rig["rig_id"], name="guided_path",
        ).one()
        assert result["via_points"] == guides
        assert profile.via_points == guides



def test_muscle_fiber_length_uses_guided_polyline_not_endpoint_chord():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="guided_length",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1],
            via_points=[{"joint_name": "root", "offset_m": [1, 0, 0]}],
        )
        result = step_muscle_activation(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"guided_length": 0.8},
            delta_seconds=0.05,
        )
    assert result["muscles"][0]["musculotendon_length_m"] == pytest.approx(
        1 + math.sqrt(2)
    )


def test_one_muscle_distributes_geometric_torque_to_multiple_joints():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="biarticular_path",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1], moment_arm_mode="geometric",
            origin_offset_m=[1, 0, 0], insertion_offset_m=[1, 0, 0],
            joint_contributions=[{"target_joint": "root", "torque_axis_xyz": [0, 0, 1]}],
        )
        for joint_name in ("root", "upper_arm"):
            configure_joint_dynamics(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], joint_name=joint_name,
                inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
                max_torque_nm=[100, 100, 100], max_speed_rad_s=[50, 50, 50],
            )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"biarticular_path": 1.0},
            delta_seconds=0.05,
        )
        frame = db.query(MuscleActivationFrameRecord).filter_by(
            simulation_id=simulation["simulation_id"], entity_id=entity_id,
        ).one()
        assert set(frame.joint_torque_vectors_nm) == {"root", "upper_arm"}
        assert frame.joint_torque_vectors_nm["upper_arm"][2] < 0
        assert frame.joint_torque_vectors_nm["root"][2] == pytest.approx(0.0, abs=1e-8)
        states = {item["joint_name"]: item for item in result["joint_state"]["joint_states"]}
        assert states["upper_arm"]["applied_torque_nm"][2] < 0
        assert states["root"]["applied_torque_nm"][2] == pytest.approx(0.0, abs=1e-8)


def test_multi_joint_muscle_requires_geometric_moment_arm_mode():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="require geometric"):
            configure_muscle_profile(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], name="invalid_multi_joint",
                origin_joint="root", insertion_joint="upper_arm",
                target_joint="upper_arm", max_isometric_force_n=100,
                optimal_fiber_length_m=1, tendon_slack_length_m=0,
                pennation_angle_rad=0, moment_arm_m=0.05,
                torque_axis_xyz=[0, 0, 1], moment_arm_mode="fixed",
                joint_contributions=[{"target_joint": "root", "torque_axis_xyz": [0, 0, 1]}],
            )


def test_multi_joint_muscle_rejects_duplicate_target_joint():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="duplicate target joints"):
            configure_muscle_profile(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], name="duplicate_multi_joint",
                origin_joint="root", insertion_joint="upper_arm",
                target_joint="upper_arm", max_isometric_force_n=100,
                optimal_fiber_length_m=1, tendon_slack_length_m=0,
                pennation_angle_rad=0, moment_arm_m=0.05,
                torque_axis_xyz=[0, 0, 1], moment_arm_mode="geometric",
                joint_contributions=[{"target_joint": "upper_arm", "torque_axis_xyz": [0, 0, 1]}],
            )

def test_muscle_profile_rejects_guide_point_outside_rig():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="references an unknown rig joint"):
            configure_muscle_profile(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], name="invalid_guided_path",
                origin_joint="root", insertion_joint="upper_arm",
                target_joint="upper_arm", max_isometric_force_n=100,
                optimal_fiber_length_m=1, tendon_slack_length_m=0,
                pennation_angle_rad=0, moment_arm_m=0.05,
                torque_axis_xyz=[0, 0, 1],
                via_points=[{"joint_name": "not_in_rig", "offset_m": [0, 0, 0]}],
            )

def test_body_control_does_not_commit_muscle_activation_without_joint_profile():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="elbow_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1], activation_tau_s=0.04,
        )
        with pytest.raises(JointDynamicsError, match="No joint dynamics profiles"):
            step_body_control(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], excitations={"elbow_flexor": 1.0},
                delta_seconds=0.05,
            )
        assert db.query(MuscleActivationFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
        ).count() == 0


def test_body_control_rolls_back_muscle_frames_when_joint_step_fails(monkeypatch):
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="elbow_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1], activation_tau_s=0.04,
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )

        def fail_joint_step(*args, **kwargs):
            raise JointDynamicsError("simulated downstream failure")

        monkeypatch.setattr(joint_dynamics, "step_joint_dynamics", fail_joint_step)
        with pytest.raises(JointDynamicsError, match="simulated downstream failure"):
            step_body_control(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], excitations={"elbow_flexor": 1.0},
                delta_seconds=0.05,
            )
        assert db.query(MuscleActivationFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
        ).count() == 0
        assert db.query(JointDynamicsFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
        ).count() == 0


def test_opposing_muscles_cancel_joint_torque_in_the_sandbox():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        common = {
            "entity_id": entity_id, "simulation_id": simulation["simulation_id"],
            "rig_id": rig["rig_id"], "origin_joint": "root",
            "insertion_joint": "upper_arm", "target_joint": "upper_arm",
            "max_isometric_force_n": 100, "optimal_fiber_length_m": 1,
            "tendon_slack_length_m": 0, "pennation_angle_rad": 0,
            "moment_arm_m": 0.05, "activation_tau_s": 0.04,
        }
        configure_muscle_profile(
            db, name="elbow_flexor", torque_axis_xyz=[0, 0, 1], **common,
        )
        configure_muscle_profile(
            db, name="elbow_extensor", torque_axis_xyz=[0, 0, -1], **common,
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            excitations={"elbow_flexor": 1.0, "elbow_extensor": 1.0},
            delta_seconds=0.05,
        )

    joint = result["joint_state"]["joint_states"][0]
    assert len(result["muscle_state"]["muscles"]) == 2
    assert joint["applied_torque_nm"][2] == pytest.approx(0.0, abs=1e-10)
    assert joint["angular_velocity_xyz_rad_s"][2] == pytest.approx(0.0, abs=1e-10)
    assert joint["angle_xyz_rad"][2] == pytest.approx(0.0, abs=1e-10)


def test_joint_torque_and_speed_are_clamped_to_profile_limits():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="high_force_actuator",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=1000,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.2,
            torque_axis_xyz=[0, 0, 1], activation_tau_s=0.04,
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[0.5, 0.5, 0.5],
            max_speed_rad_s=[0.01, 0.01, 0.01],
        )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"high_force_actuator": 1.0},
            delta_seconds=0.05,
        )
        stored_frame = db.query(MuscleActivationFrameRecord).filter_by(
            simulation_id=simulation["simulation_id"],
            entity_id=entity_id,
        ).one()
        assert stored_frame.fiber_velocity_m_s == pytest.approx(0.0)
        assert stored_frame.force_length_factor == pytest.approx(1.0)
        assert stored_frame.force_velocity_factor == pytest.approx(1.0)

    muscle = result["muscle_state"]["muscles"][0]
    joint = result["joint_state"]["joint_states"][0]
    assert muscle["torque_nm"] > 0.5
    assert joint["applied_torque_nm"][2] == pytest.approx(0.5)
    assert joint["angular_velocity_xyz_rad_s"][2] == pytest.approx(0.01)
    assert joint["angle_xyz_rad"][2] == pytest.approx(0.0005)


def test_geometric_moment_arm_matches_finite_difference_path_derivative():
    moment_arm = _estimate_geometric_moment_arm(
        origin_m=[0, 1, 0], insertion_m=[1, 0, 0],
        pivot_m=[0, 0, 0], axis_world=[0, 0, 1],
        origin_moves=False, insertion_moves=True,
    )
    assert moment_arm == pytest.approx(1 / math.sqrt(2), rel=1e-6)



def test_profile_geometric_moment_arm_uses_rig_hierarchy_and_pose_transforms():
    hierarchy = [
        {"index": 0, "name": "root", "parent_index": -1},
        {"index": 1, "name": "elbow", "parent_index": 0},
        {"index": 2, "name": "forearm", "parent_index": 1},
    ]
    transforms = [
        {"name": "root", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
        {"name": "elbow", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
        {"name": "forearm", "global_position_m": [1, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
    ]
    moment_arm = _estimate_profile_geometric_moment_arm(
        hierarchy, transforms, origin_joint="root",
        insertion_joint="forearm", target_joint="elbow",
        origin_offset_m=[0, 1, 0], insertion_offset_m=[0, 0, 0],
        torque_axis_xyz=[0, 0, 1],
    )
    assert moment_arm == pytest.approx(1 / math.sqrt(2), rel=1e-6)



def test_polyline_moment_arm_accounts_for_individual_guide_point_motion():
    points = [[0, 1, 0], [1, 1, 0], [2, 0, 0]]
    moving = _estimate_polyline_geometric_moment_arm(
        points, [0, 0, 1], [0, 0, 0], [False, False, True],
    )
    rigidly_moving = _estimate_polyline_geometric_moment_arm(
        points, [0, 0, 1], [0, 0, 0], [True, True, True],
    )
    assert moving == pytest.approx(math.sqrt(2), rel=1e-6)
    assert rigidly_moving == pytest.approx(0.0, abs=1e-9)


def test_profile_geometric_moment_arm_includes_skeletal_guide_points():
    hierarchy = [
        {"index": 0, "name": "root", "parent_index": -1},
        {"index": 1, "name": "joint", "parent_index": 0},
        {"index": 2, "name": "endpoint", "parent_index": 1},
    ]
    transforms = [
        {"name": "root", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
        {"name": "joint", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
        {"name": "endpoint", "global_position_m": [2, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
    ]
    result = _estimate_profile_geometric_moment_arm(
        hierarchy, transforms, origin_joint="root",
        insertion_joint="endpoint", target_joint="joint",
        origin_offset_m=[0, 1, 0], insertion_offset_m=[0, 0, 0],
        torque_axis_xyz=[0, 0, 1],
        via_points=[{"joint_name": "root", "offset_m": [1, 1, 0]}],
    )
    assert result == pytest.approx(math.sqrt(2), rel=1e-6)

def test_profile_geometric_moment_arm_rotates_local_axis_into_world_space():
    hierarchy = [
        {"index": 0, "name": "root", "parent_index": -1},
        {"index": 1, "name": "joint", "parent_index": 0},
        {"index": 2, "name": "endpoint", "parent_index": 1},
    ]
    half = math.sqrt(0.5)
    transforms = [
        {"name": "root", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, 0, 1], "global_scale": 1},
        {"name": "joint", "global_position_m": [0, 0, 0],
         "global_rotation_xyzw": [0, 0, half, half], "global_scale": 1},
        {"name": "endpoint", "global_position_m": [1, 0, 0],
         "global_rotation_xyzw": [0, 0, half, half], "global_scale": 1},
    ]
    result = _estimate_profile_geometric_moment_arm(
        hierarchy, transforms, origin_joint="root",
        insertion_joint="endpoint", target_joint="joint",
        origin_offset_m=[0, 1, 0], insertion_offset_m=[0, 0, 0],
        torque_axis_xyz=[1, 0, 0],
    )
    expected = _estimate_geometric_moment_arm(
        [0, 1, 0], [1, 0, 0], [0, 0, 0],
        [0, 1, 0], origin_moves=False, insertion_moves=True,
    )
    assert result == pytest.approx(expected, rel=1e-6)

def test_geometric_moment_arm_is_zero_when_both_attachments_rotate_together():
    moment_arm = _estimate_geometric_moment_arm(
        origin_m=[0, 1, 0], insertion_m=[1, 0, 0],
        pivot_m=[0, 0, 0], axis_world=[0, 0, 4],
        origin_moves=True, insertion_moves=True,
    )
    assert moment_arm == pytest.approx(0.0, abs=1e-9)


def test_geometric_moment_arm_rejects_zero_rotation_axis():
    from app.ai.muscle_dynamics import MuscleDynamicsError

    with pytest.raises(MuscleDynamicsError, match="cannot be a zero vector"):
        _estimate_geometric_moment_arm(
            origin_m=[0, 1, 0], insertion_m=[1, 0, 0],
            pivot_m=[0, 0, 0], axis_world=[0, 0, 0],
            origin_moves=False, insertion_moves=True,
        )


def test_force_velocity_factor_is_isometric_at_zero_velocity():
    assert _force_velocity_factor(0.0, 0.1) == pytest.approx(1.0)


def test_force_velocity_factor_reduces_shortening_force_and_reaches_zero_at_limit():
    assert _force_velocity_factor(-0.5, 0.1) == pytest.approx(0.5)
    assert _force_velocity_factor(-1.0, 0.1) == pytest.approx(0.0)


def test_force_velocity_factor_increases_lengthening_force_with_a_hard_cap():
    assert 1.0 < _force_velocity_factor(0.025, 0.1) < 1.5
    assert _force_velocity_factor(10.0, 0.1) == pytest.approx(1.5)


def test_force_velocity_factor_rejects_non_finite_velocity():
    from app.ai.muscle_dynamics import MuscleDynamicsError

    with pytest.raises(MuscleDynamicsError, match="finite number"):
        _force_velocity_factor(float("nan"), 0.1)


def test_joint_dynamics_ignores_history_from_another_simulation():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        muscle = configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="isolated_muscle",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1], activation_tau_s=0.04,
        )
        joint_profile = configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        other_simulation = create_simulation(
            db, entity_id=entity_id, scene_name="foreign-history-test",
            seed=44, world_state={},
        )
        now = datetime.now(timezone.utc)
        db.add(MuscleActivationFrameRecord(
            frame_id=str(uuid4()), muscle_id=muscle["muscle_id"],
            rig_id=rig["rig_id"], simulation_id=other_simulation["simulation_id"],
            entity_id=entity_id, revision=999, excitation=1.0, activation=1.0,
            musculotendon_length_m=1.0, normalized_fiber_length=1.0,
            fiber_velocity_m_s=0.0, force_length_factor=1.0,
            force_velocity_factor=1.0, force_n=100.0, torque_nm=5.0,
            created_at=now,
        ))
        db.add(JointDynamicsFrameRecord(
            frame_id=str(uuid4()), profile_id=joint_profile["profile_id"],
            rig_id=rig["rig_id"], simulation_id=other_simulation["simulation_id"],
            entity_id=entity_id, revision=999,
            applied_torque_nm=[0.0, 0.0, 5.0],
            angle_xyz_rad=[1.0, 0.0, 0.0],
            angular_velocity_xyz_rad_s=[0.0, 0.0, 1.0],
            created_at=now,
        ))
        db.commit()

        result = joint_dynamics.step_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], delta_seconds=0.05,
        )

    joint = result["joint_states"][0]
    assert joint["applied_torque_nm"] == pytest.approx([0.0, 0.0, 0.0])
    assert joint["angle_xyz_rad"] == pytest.approx([0.0, 0.0, 0.0])
    assert joint["angular_velocity_xyz_rad_s"] == pytest.approx([0.0, 0.0, 0.0])


def test_joint_hierarchy_identifies_target_descendants_and_fixed_ancestors():
    hierarchy = [
        {"index": 0, "name": "root", "parent_index": -1},
        {"index": 1, "name": "shoulder", "parent_index": 0},
        {"index": 2, "name": "upper_arm", "parent_index": 1},
        {"index": 3, "name": "forearm", "parent_index": 2},
        {"index": 4, "name": "other_branch", "parent_index": 0},
    ]
    assert _joint_moves_with_target(hierarchy, "shoulder", "shoulder") is True
    assert _joint_moves_with_target(hierarchy, "forearm", "shoulder") is True
    assert _joint_moves_with_target(hierarchy, "root", "shoulder") is False
    assert _joint_moves_with_target(hierarchy, "other_branch", "shoulder") is False


def test_joint_hierarchy_rejects_cycles_and_unknown_endpoints():
    hierarchy = [
        {"index": 0, "name": "root", "parent_index": 1},
        {"index": 1, "name": "child", "parent_index": 0},
    ]
    from app.ai.muscle_dynamics import MuscleDynamicsError

    with pytest.raises(MuscleDynamicsError, match="cycle"):
        _joint_moves_with_target(hierarchy, "child", "root")
    with pytest.raises(MuscleDynamicsError, match="must exist"):
        _joint_moves_with_target(hierarchy, "missing", "root")



def test_body_control_rejects_stale_revision_before_writing_frames():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="revision_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1],
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        with pytest.raises(JointDynamicsError, match="revision conflict"):
            step_body_control(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], excitations={"revision_flexor": 1.0},
                delta_seconds=0.02, expected_pose_revision=0,
            )
        assert db.query(MuscleActivationFrameRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
        ).count() == 0
        assert db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).count() == 1


def test_body_control_can_join_caller_transaction():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="transaction_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1],
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"transaction_flexor": 0.5},
            delta_seconds=0.02, expected_pose_revision=1, commit=False,
        )
        assert result["joint_state"]["body_pose_revision"] == 2
        db.rollback()
    with SessionLocal() as db:
        assert db.query(MuscleActivationFrameRecord).filter_by(
            simulation_id=simulation["simulation_id"],
        ).count() == 0
        assert db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).count() == 1


@pytest.mark.parametrize("oversized_integer", [10 ** 1000])
def test_muscle_numeric_validators_reject_integer_float_conversion_overflow(oversized_integer):
    with pytest.raises(MuscleDynamicsError, match="finite"):
        _vector([oversized_integer, 0, 0], "test_vector")
    with pytest.raises(MuscleDynamicsError, match="finite"):
        _bounded_number(oversized_integer, "test_number", 0, 1)
    with pytest.raises(MuscleDynamicsError, match="finite"):
        _estimate_geometric_moment_arm(
            origin_m=[oversized_integer, 0, 0],
            insertion_m=[1, 0, 0],
            pivot_m=[0, 0, 0],
            axis_world=[0, 0, 1],
            origin_moves=False,
            insertion_moves=True,
        )


@pytest.mark.parametrize("oversized_integer", [10 ** 1000])
def test_joint_numeric_validator_rejects_integer_float_conversion_overflow(oversized_integer):
    with pytest.raises(JointDynamicsError, match="finite"):
        _triple([oversized_integer, 1, 1], "test_triple", 0, 10)


@pytest.mark.parametrize("oversized_integer", [10 ** 1000])
def test_body_kinematics_numeric_validator_rejects_integer_float_conversion_overflow(oversized_integer):
    with pytest.raises(BodyKinematicsError, match="finite"):
        _finite_vector([oversized_integer, 0, 0], 3, "test_vector")
    with pytest.raises(BodyKinematicsError, match="finite"):
        _validated_hierarchy([
            {
                "index": 0,
                "name": "root",
                "parent_index": -1,
                "local_position_m": [0, 0, 0],
                "local_rotation_xyzw": [0, 0, 0, 1],
                "local_scale": oversized_integer,
            }
        ])


def test_body_kinematics_rejects_quaternion_norm_overflow():
    with pytest.raises(BodyKinematicsError, match="finite, non-zero norm"):
        _normalize_quaternion([1e308, 0, 0, 0], "test_quaternion")


def test_body_control_rejects_oversized_integer_timestep_before_database_access():
    with SessionLocal() as db:
        with pytest.raises(JointDynamicsError, match="finite"):
            step_body_control(
                db,
                entity_id="entity",
                simulation_id="simulation",
                rig_id="rig",
                excitations={},
                delta_seconds=10 ** 1000,
            )
        with pytest.raises(JointDynamicsError, match="finite"):
            step_joint_dynamics(
                db,
                entity_id="entity",
                simulation_id="simulation",
                rig_id="rig",
                delta_seconds=10 ** 1000,
            )


def test_geometric_moment_arm_rejects_unbounded_coordinates_and_axes():
    with pytest.raises(MuscleDynamicsError, match="finite bounded"):
        _estimate_geometric_moment_arm(
            origin_m=[100001, 0, 0],
            insertion_m=[1, 0, 0],
            pivot_m=[0, 0, 0],
            axis_world=[0, 0, 1],
            origin_moves=False,
            insertion_moves=True,
        )
    with pytest.raises(MuscleDynamicsError, match="finite bounded"):
        _estimate_geometric_moment_arm(
            origin_m=[0, 1, 0],
            insertion_m=[1, 0, 0],
            pivot_m=[0, 0, 0],
            axis_world=[1e308, 0, 0],
            origin_moves=False,
            insertion_moves=True,
        )


def test_body_rig_rejects_boolean_joint_index():
    with pytest.raises(BodyKinematicsError, match="indices must be contiguous"):
        _validated_hierarchy([
            {
                "index": 0,
                "name": "root",
                "parent_index": -1,
                "local_position_m": [0, 0, 0],
                "local_rotation_xyzw": [0, 0, 0, 1],
            },
            {
                "index": True,
                "name": "child",
                "parent_index": 0,
                "local_position_m": [0, 1, 0],
                "local_rotation_xyzw": [0, 0, 0, 1],
            },
        ])



def test_body_control_passes_current_pose_tendon_path_override_into_muscle_and_joint_step():
    from app.ai.surface_collision import build_triangle_mesh_surface
    from app.ai.surface_bvh import build_triangle_mesh_bvh
    from app.ai.tendon_wrap_path import build_tendon_path_chain_candidate

    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        configure_muscle_profile(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], name="path_flexor",
            origin_joint="root", insertion_joint="upper_arm",
            target_joint="upper_arm", max_isometric_force_n=100,
            optimal_fiber_length_m=1, tendon_slack_length_m=0,
            pennation_angle_rad=0, moment_arm_m=0.05,
            torque_axis_xyz=[0, 0, 1],
            origin_offset_m=[0.2, 0.2, 1],
            insertion_offset_m=[0.4, -0.8, 1],
        )
        configure_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], joint_name="upper_arm",
            inertia_kg_m2=[1, 1, 1], damping_nm_s_rad=[0, 0, 0],
            max_torque_nm=[10, 10, 10], max_speed_rad_s=[10, 10, 10],
        )
        surface = build_triangle_mesh_surface(
            [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
            [[0, 1, 2]],
        )
        candidate = build_tendon_path_chain_candidate(
            [0.2, 0.2, 1], [0.4, 0.2, 1],
            build_triangle_mesh_bvh(surface),
        )
        current_pose = db.query(BodyPoseRecord).filter_by(
            entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        ).order_by(BodyPoseRecord.revision.desc()).first()
        assert current_pose is not None
        current_surface_revisions = {
            "path_flexor": {"asset_revision": 3, "geometry_revision": 7}
        }
        with pytest.raises(MuscleDynamicsError, match="pose revision is stale"):
            step_body_control(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], excitations={"path_flexor": 1.0},
                delta_seconds=0.05,
                tendon_path_overrides={"path_flexor": {
                    "body_pose_revision": current_pose.revision - 1,
                    "asset_revision": 3, "geometry_revision": 7,
                    "report": candidate,
                }},
                current_tendon_surface_revisions=current_surface_revisions,
            )
        with pytest.raises(MuscleDynamicsError, match="asset_revision is stale"):
            step_body_control(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], excitations={"path_flexor": 1.0},
                delta_seconds=0.05,
                tendon_path_overrides={"path_flexor": {
                    "body_pose_revision": current_pose.revision,
                    "asset_revision": 2, "geometry_revision": 7,
                    "report": candidate,
                }},
                current_tendon_surface_revisions=current_surface_revisions,
            )
        with pytest.raises(MuscleDynamicsError, match="geometry_revision is stale"):
            step_body_control(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], excitations={"path_flexor": 1.0},
                delta_seconds=0.05,
                tendon_path_overrides={"path_flexor": {
                    "body_pose_revision": current_pose.revision,
                    "asset_revision": 3, "geometry_revision": 6,
                    "report": candidate,
                }},
                current_tendon_surface_revisions=current_surface_revisions,
            )
        result = step_body_control(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], excitations={"path_flexor": 1.0},
            delta_seconds=0.05,
            tendon_path_overrides={"path_flexor": {
                "body_pose_revision": current_pose.revision,
                "asset_revision": 3, "geometry_revision": 7,
                "report": candidate,
            }},
            current_tendon_surface_revisions=current_surface_revisions,
        )

    muscle = result["muscle_state"]["muscles"][0]
    joint = result["joint_state"]["joint_states"][0]
    assert muscle["tendon_path_source"] == "external_tendon_geometry_candidate"
    assert muscle["tendon_path_report_status"] == "generated_tendon_path_chain_candidate"
    assert muscle["tendon_path_candidate_status"] == "continuous_surface_with_free_segments_candidate"
    assert muscle["tendon_path_search_complete"] is True
    assert muscle["tendon_path_body_pose_revision"] == current_pose.revision
    assert muscle["tendon_path_asset_revision"] == 3
    assert muscle["tendon_path_geometry_revision"] == 7
    assert muscle["musculotendon_length_m"] == pytest.approx(2.2, abs=1e-7)
    assert joint["applied_torque_nm"][2] == pytest.approx(muscle["torque_nm"])
    assert result["control_status"] == "sandbox_only"
