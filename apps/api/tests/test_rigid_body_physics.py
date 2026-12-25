import pytest
from fastapi.testclient import TestClient

from app.ai.body_kinematics import register_body_rig, apply_body_pose
from app.ai.rigid_body_physics import (
    RigidBodyPhysicsError, configure_rigid_body, step_rigid_body,
)
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import SessionLocal
from app.main import app
from app.models import RigidBodyFrameRecord, BodyPoseRecord


client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def make_rig(entity_id, world_state=None):
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="rigid-body-test",
            seed=29, world_state=world_state or {},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="physics-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "root", "parent_index": -1,
                 "local_position_m": [0, 0, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 1, "name": "chest", "parent_index": 0,
                 "local_position_m": [0, 0.5, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        return simulation, rig


def test_rigid_body_gravity_moves_root_and_all_joint_world_transforms():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={}, root_position_m=[1.0, 2.0, 3.0],
        )
        configure_rigid_body(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], mass_kg=10, collision_radius_m=0.2,
            restitution=0, friction=0.5,
        )
        result = step_rigid_body(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], delta_seconds=0.05,
        )
        pose = db.query(BodyPoseRecord).filter_by(
            rig_id=rig["rig_id"], revision=2,
        ).one()
        frame = db.query(RigidBodyFrameRecord).filter_by(
            rig_id=rig["rig_id"], revision=1,
        ).one()
        from app.ai.context import build_cognition_context
        cognition = build_cognition_context(db, entity_id=entity_id, objective="Assess body position and ground contact")
    assert result["physics_status"] == "sandbox_translation_only"
    assert result["contact_ground"] is False
    assert result["velocity_xyz_m_s"][1] == pytest.approx(-0.4905)
    assert result["position_xyz_m"][1] == pytest.approx(1.975475)
    assert pose.root_position_m == pytest.approx(result["position_xyz_m"])
    assert pose.global_transforms[0]["global_position_m"] == pytest.approx(result["position_xyz_m"])
    assert pose.global_transforms[1]["global_position_m"] == pytest.approx([1.0, 2.475475, 3.0])
    assert frame.acceleration_xyz_m_s2[1] == pytest.approx(-9.81)
    sensed = cognition["simulation_world"]["articulated_bodies"][0]
    assert sensed["root_position_m"] == pytest.approx(result["position_xyz_m"])
    assert sensed["rigid_body"]["velocity_xyz_m_s"][1] == pytest.approx(-0.4905)
    assert sensed["rigid_body"]["contact_ground"] is False


def test_ground_contact_clamps_penetration_and_applies_bounded_friction():
    entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    with SessionLocal() as db:
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={}, root_position_m=[0.0, 0.25, 0.0],
        )
        profile = configure_rigid_body(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], mass_kg=10, collision_radius_m=0.25,
            restitution=0, friction=0.5,
        )
        db.add(RigidBodyFrameRecord(
            frame_id="seeded-motion-state", profile_id=profile["profile_id"],
            rig_id=rig["rig_id"], simulation_id=simulation["simulation_id"],
            entity_id=entity_id, revision=1,
            position_xyz_m=[0.0, 0.25, 0.0], velocity_xyz_m_s=[2.0, 0.0, 0.0],
            acceleration_xyz_m_s2=[0.0, 0.0, 0.0], contact_ground=True,
            normal_impulse_ns=0.0, friction_impulse_ns=0.0,
        ))
        db.commit()
        result = step_rigid_body(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], delta_seconds=0.05,
        )
        stored = db.query(RigidBodyFrameRecord).filter_by(
            rig_id=rig["rig_id"], revision=2,
        ).one()
    assert result["contact_ground"] is True
    assert result["position_xyz_m"][1] == pytest.approx(0.25)
    assert result["velocity_xyz_m_s"][1] == pytest.approx(0.0)
    assert result["normal_impulse_ns"] == pytest.approx(4.905)
    assert result["friction_impulse_ns"] == pytest.approx(2.4525)
    assert result["velocity_xyz_m_s"][0] == pytest.approx(1.75475)
    assert stored.contact_ground is True


def test_rigid_body_profile_and_step_are_entity_scoped_and_bounded():
    entity_id = create_life()
    other_entity_id = create_life()
    simulation, rig = make_rig(entity_id)
    other_simulation, _ = make_rig(other_entity_id)
    with SessionLocal() as db:
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        with pytest.raises(RigidBodyPhysicsError, match="outside supported bounds"):
            configure_rigid_body(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], mass_kg=0, collision_radius_m=0.2,
            )
        configure_rigid_body(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], mass_kg=5, collision_radius_m=0.2,
        )
        with pytest.raises(RigidBodyPhysicsError, match="not configured"):
            step_rigid_body(
                db, entity_id=other_entity_id, simulation_id=other_simulation["simulation_id"],
                rig_id=rig["rig_id"], delta_seconds=0.01,
            )
        with pytest.raises(RigidBodyPhysicsError, match="outside supported bounds"):
            step_rigid_body(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], delta_seconds=0.2,
            )
