import math
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient

from app.ai.body_kinematics import apply_body_pose, apply_mhr_skeleton_pose, register_mhr_body_rig
from app.database import SessionLocal
from app.models import LifeRecord, UserRecord
from app.main import app
from app.ai.simulation_world import add_world_object, create_simulation


client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def test_mhr_global_skeleton_round_trips_parent_rotation_and_scale():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    entity_id = response.json()["entity_id"]

    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="mhr-rig-roundtrip",
            seed=47, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="mhr-rig-roundtrip-body",
        )

        half_turn = math.sqrt(0.5)
        skeleton = {
            "space": "global",
            "coordinate_units": "meters",
            "quaternion_order": "xyzw",
            "scale_semantics": "uniform_multiplicative",
            "joint_count": 2,
            "joints": [
                {
                    "index": 0, "name": "root", "parent_index": -1,
                    "global_position_m": [1.0, 2.0, 3.0],
                    "global_rotation_xyzw": [0.0, 0.0, half_turn, half_turn],
                    "global_scale": 2.0,
                },
                {
                    "index": 1, "name": "child", "parent_index": 0,
                    "global_position_m": [1.0, 4.0, 3.0],
                    "global_rotation_xyzw": [0.0, 0.0, half_turn, half_turn],
                    "global_scale": 1.0,
                },
            ],
        }
        rig = register_mhr_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], skeleton=skeleton,
        )
        pose = apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        posed_frame = {
            **skeleton,
            "joints": [
                {
                    **skeleton["joints"][0],
                    "global_position_m": [1.5, 2.0, 3.0],
                },
                {
                    **skeleton["joints"][1],
                    "global_position_m": [1.5, 4.0, 3.0],
                    "global_rotation_xyzw": [0.5, 0.5, 0.5, 0.5],
                },
            ],
        }
        updated_pose = apply_mhr_skeleton_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], skeleton=posed_frame, expected_revision=1,
        )
        invalid_frame = {
            **posed_frame,
            "joints": [
                posed_frame["joints"][0],
                {**posed_frame["joints"][1], "global_position_m": [1.5, 4.1, 3.0]},
            ],
        }
        with pytest.raises(ValueError, match="bone offset"):
            apply_mhr_skeleton_pose(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], skeleton=invalid_frame, expected_revision=2,
            )
        with pytest.raises(ValueError, match="revision conflict"):
            apply_mhr_skeleton_pose(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], skeleton=posed_frame, expected_revision=1,
            )

    root, child = pose["global_transforms"]
    assert root["global_position_m"] == [1.0, 2.0, 3.0]
    assert child["global_position_m"] == pytest.approx([1.0, 4.0, 3.0])
    assert child["global_scale"] == pytest.approx(1.0)
    assert child["global_rotation_xyzw"] == pytest.approx(
        [0.0, 0.0, half_turn, half_turn]
    )
    updated_root, updated_child = updated_pose["global_transforms"]
    assert updated_root["global_position_m"] == pytest.approx([1.5, 2.0, 3.0])
    assert updated_child["global_position_m"] == pytest.approx([1.5, 4.0, 3.0])
    assert updated_child["global_rotation_xyzw"] == pytest.approx([0.5, 0.5, 0.5, 0.5])
    assert updated_pose["source_skeleton_joint_count"] == 2



def test_127_joint_mhr_global_local_roundtrip_preserves_branching_transforms():
    """验证服务端真实注册/正向运动学代码可往返 127 关节全局变换。"""
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    entity_id = response.json()["entity_id"]

    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="mhr-127-global-local-roundtrip",
            seed=127, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="mhr-127-roundtrip-body",
        )
        joints = []
        for index in range(127):
            angle = index * 0.013
            joints.append({
                "index": index,
                "name": f"mhr_joint_{index}",
                "parent_index": -1 if index == 0 else (index - 1) // 2,
                "global_position_m": [
                    0.2 + index * 0.001,
                    0.3 + (index.bit_length() - 1) * 0.017,
                    -0.1 + index * 0.0007,
                ],
                "global_rotation_xyzw": [
                    0.0, 0.0, math.sin(angle / 2.0), math.cos(angle / 2.0),
                ],
                "global_scale": 1.0 + index * 0.001,
            })
        skeleton = {
            "space": "global",
            "coordinate_units": "meters",
            "quaternion_order": "xyzw",
            "scale_semantics": "uniform_multiplicative",
            "joint_count": 127,
            "joints": joints,
        }
        rig = register_mhr_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], skeleton=skeleton,
        )
        pose = apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )

    assert pose["joint_count"] == 127
    assert len(pose["global_transforms"]) == 127
    assert [item["parent_index"] for item in pose["global_transforms"]] == [
        item["parent_index"] for item in joints
    ]
    max_position_error = 0.0
    max_rotation_error = 0.0
    max_scale_error = 0.0
    for expected, actual in zip(joints, pose["global_transforms"]):
        position_error = math.sqrt(sum(
            (expected["global_position_m"][axis] - actual["global_position_m"][axis]) ** 2
            for axis in range(3)
        ))
        max_position_error = max(max_position_error, position_error)
        expected_q = expected["global_rotation_xyzw"]
        actual_q = actual["global_rotation_xyzw"]
        dot = min(1.0, abs(sum(expected_q[axis] * actual_q[axis] for axis in range(4))))
        max_rotation_error = max(max_rotation_error, 2.0 * math.acos(dot))
        max_scale_error = max(
            max_scale_error,
            abs(expected["global_scale"] - actual["global_scale"]),
        )
    assert max_position_error <= 1e-5
    assert max_rotation_error <= 1e-5
    assert max_scale_error <= 1e-5


def test_authenticated_mhr_frame_api_registers_and_revision_guards_pose():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    entity_id = response.json()["entity_id"]

    simulation_response = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "mhr-frame-api", "seed": 73, "world_state": {}},
    )
    assert simulation_response.status_code == 200
    simulation = simulation_response.json()
    agent_response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}/objects",
        json={"kind": "agent", "name": "mhr-frame-api-body"},
    )
    assert agent_response.status_code == 200
    agent = agent_response.json()

    skeleton = {
        "space": "global",
        "coordinate_units": "meters",
        "quaternion_order": "xyzw",
        "scale_semantics": "uniform_multiplicative",
        "joint_count": 1,
        "joints": [{
            "index": 0, "name": "root", "parent_index": -1,
            "global_position_m": [0.0, 0.0, 0.0],
            "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            "global_scale": 1.0,
        }],
    }
    registered = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}/objects/{agent['object_id']}/mhr-rig",
        json={"skeleton": skeleton},
    )
    assert registered.status_code == 200
    rig_id = registered.json()["rig_id"]

    next_frame = {
        **skeleton,
        "joints": [{
            **skeleton["joints"][0],
            "global_position_m": [0.25, 0.0, 0.0],
        }],
    }
    frame_url = (
        f"/api/v1/life/{entity_id}/simulations/{simulation['simulation_id']}"
        f"/mhr-rigs/{rig_id}/frames"
    )
    applied = client.post(
        frame_url, json={"expected_revision": 0, "skeleton": next_frame},
    )
    assert applied.status_code == 200
    assert applied.json()["revision"] == 1
    assert applied.json()["global_transforms"][0]["global_position_m"] == pytest.approx(
        [0.25, 0.0, 0.0]
    )

    stale = client.post(
        frame_url, json={"expected_revision": 0, "skeleton": next_frame},
    )
    assert stale.status_code == 409



def test_mhr_rig_registration_rejects_boolean_joint_count_and_index():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    entity_id = response.json()["entity_id"]
    simulation_response = client.post(
        f"/api/v1/life/{entity_id}/simulations",
        json={"scene_name": "mhr-bool-validation", "seed": 81, "world_state": {}},
    )
    assert simulation_response.status_code == 200
    simulation_id = simulation_response.json()["simulation_id"]
    object_response = client.post(
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}/objects",
        json={"kind": "agent", "name": "mhr-bool-validation-body"},
    )
    assert object_response.status_code == 200
    object_id = object_response.json()["object_id"]
    skeleton = {
        "space": "global",
        "coordinate_units": "meters",
        "quaternion_order": "xyzw",
        "scale_semantics": "uniform_multiplicative",
        "joint_count": 1,
        "joints": [{
            "index": 0,
            "name": "root",
            "parent_index": -1,
            "global_position_m": [0.0, 0.0, 0.0],
            "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            "global_scale": 1.0,
        }],
    }
    url = (
        f"/api/v1/life/{entity_id}/simulations/{simulation_id}"
        f"/objects/{object_id}/mhr-rig"
    )
    bad_count = {**skeleton, "joint_count": True}
    count_response = client.post(url, json={"skeleton": bad_count})
    assert count_response.status_code == 422

    bad_index = {
        **skeleton,
        "joints": [{**skeleton["joints"][0], "index": False}],
    }
    index_response = client.post(url, json={"skeleton": bad_index})
    assert index_response.status_code == 422


def test_admin_bearer_cannot_register_or_ingest_mhr_for_owned_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    entity_id = response.json()["entity_id"]
    owner_id = str(uuid4())
    with SessionLocal() as db:
        db.add(UserRecord(
            user_id=owner_id, username=f"mhr-owner-{owner_id[:8]}",
            password_hash="test-only", is_active=True,
        ))
        life = db.get(LifeRecord, entity_id)
        life.owner_user_id = owner_id
        db.commit()

    skeleton = {
        "space": "global",
        "coordinate_units": "meters",
        "quaternion_order": "xyzw",
        "scale_semantics": "uniform_multiplicative",
        "joint_count": 1,
        "joints": [{
            "index": 0, "name": "root", "parent_index": -1,
            "global_position_m": [0.0, 0.0, 0.0],
            "global_rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            "global_scale": 1.0,
        }],
    }
    register = client.post(
        f"/api/v1/life/{entity_id}/simulations/sim-owned/objects/object-owned/mhr-rig",
        json={"skeleton": skeleton},
    )
    assert register.status_code == 403

    ingest = client.post(
        f"/api/v1/life/{entity_id}/simulations/sim-owned/mhr-rigs/rig-owned/frames",
        json={"expected_revision": 0, "skeleton": skeleton},
    )
    assert ingest.status_code == 403
