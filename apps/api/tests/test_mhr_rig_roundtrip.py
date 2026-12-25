import math

import pytest

from fastapi.testclient import TestClient

from app.ai.body_kinematics import apply_body_pose, register_mhr_body_rig
from app.database import SessionLocal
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

    root, child = pose["global_transforms"]
    assert root["global_position_m"] == [1.0, 2.0, 3.0]
    assert child["global_position_m"] == pytest.approx([1.0, 4.0, 3.0])
    assert child["global_scale"] == pytest.approx(1.0)
    assert child["global_rotation_xyzw"] == pytest.approx(
        [0.0, 0.0, half_turn, half_turn]
    )
