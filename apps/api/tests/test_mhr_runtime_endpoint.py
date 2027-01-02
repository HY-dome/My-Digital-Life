import base64
import hashlib
import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from app.ai.body_kinematics import register_mhr_body_rig
from app.ai.mhr_runtime_principals import register_runtime_key, register_runtime_principal
from app.ai.mhr_runtime_request_auth import encode_base64url, sign_request
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import SessionLocal
from app.main import app
from app.models import LifeRecord, MhrRuntimeNonceRecord, MhrRuntimePrincipalRecord


client = TestClient(app)
RUNTIME_SECRET = b"mhr-runtime-endpoint-test-secret-" + b"z" * 16


def _runtime_fixture(monkeypatch):
    entity_id = f"runtime-life-{uuid4()}"
    with SessionLocal() as db:
        db.add(LifeRecord(entity_id=entity_id, owner_user_id=None))
        db.flush()
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="runtime-hmac-endpoint",
            seed=17, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="runtime-hmac-body",
        )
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
        rig = register_mhr_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], skeleton=skeleton,
        )
        runtime_id = f"runtime-{uuid4()}"
        register_runtime_principal(
            db, runtime_id=runtime_id, entity_id=entity_id,
            simulation_id=simulation["simulation_id"], rig_id=rig["rig_id"],
            scopes=["pose_frame:write"],
            actor_type="system_provisioner", actor_id="endpoint-test-provisioner",
        )
        register_runtime_key(
            db, runtime_id=runtime_id, key_id="key-v1", secret=RUNTIME_SECRET,
            actor_type="system_provisioner", actor_id="endpoint-test-provisioner",
        )
        db.commit()

    monkeypatch.setenv(
        "MHR_RUNTIME_HMAC_KEYRING_JSON",
        json.dumps([{
            "runtime_id": runtime_id,
            "key_id": "key-v1",
            "secret_base64": base64.b64encode(RUNTIME_SECRET).decode("ascii"),
        }]),
    )
    return entity_id, simulation["simulation_id"], rig["rig_id"], runtime_id, skeleton


def _signed_headers(runtime_id, body, nonce):
    timestamp = str(int(time.time()))
    body_sha256 = hashlib.sha256(body).hexdigest()
    fields = {
        "method": "POST",
        "canonical_path": f"/api/v1/mhr-runtime/{runtime_id}/frames",
        "body_sha256": body_sha256,
        "timestamp": timestamp,
        "nonce": nonce,
        "runtime_id": runtime_id,
        "key_id": "key-v1",
    }
    signature = sign_request(RUNTIME_SECRET, **fields)
    return {
        "content-type": "application/json",
        "x-mhr-runtime-id": runtime_id,
        "x-mhr-key-id": "key-v1",
        "x-mhr-timestamp": timestamp,
        "x-mhr-nonce": nonce,
        "x-mhr-signature": signature,
    }


def test_runtime_hmac_endpoint_applies_pose_and_rejects_replayed_nonce(monkeypatch):
    _, _, _, runtime_id, skeleton = _runtime_fixture(monkeypatch)
    next_frame = {
        **skeleton,
        "joints": [{
            **skeleton["joints"][0],
            "global_position_m": [0.2, 0.0, 0.0],
        }],
    }
    body = json.dumps(
        {"expected_revision": 0, "skeleton": next_frame},
        separators=(",", ":"),
    ).encode("utf-8")
    nonce = encode_base64url(b"runtime-nonce-001")
    headers = _signed_headers(runtime_id, body, nonce)
    url = f"/api/v1/mhr-runtime/{runtime_id}/frames"

    response = client.post(url, content=body, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["revision"] == 1
    assert response.json()["runtime_ingestion"] is True
    assert response.json()["execution_scope"] == "sandbox_pose_input_only"
    assert response.json()["external_actuators_connected"] is False

    replay = client.post(url, content=body, headers=headers)
    assert replay.status_code == 409
    assert "nonce" in replay.text.lower()



def test_runtime_hmac_endpoint_returns_forbidden_for_missing_scope_without_consuming_nonce(monkeypatch):
    _, _, _, runtime_id, skeleton = _runtime_fixture(monkeypatch)
    with SessionLocal() as db:
        principal = db.get(MhrRuntimePrincipalRecord, runtime_id)
        principal.scopes = []
        db.commit()

    body = json.dumps(
        {"expected_revision": 0, "skeleton": skeleton},
        separators=(",", ":"),
    ).encode("utf-8")
    nonce = encode_base64url(b"runtime-scope-denied-01")
    headers = _signed_headers(runtime_id, body, nonce)
    response = client.post(
        f"/api/v1/mhr-runtime/{runtime_id}/frames",
        content=body,
        headers=headers,
    )
    assert response.status_code == 403
    with SessionLocal() as db:
        assert db.query(MhrRuntimeNonceRecord).filter_by(
            runtime_id=runtime_id, nonce=nonce
        ).count() == 0


def test_runtime_hmac_endpoint_rejects_invalid_signature_without_bearer(monkeypatch):
    _, _, _, runtime_id, skeleton = _runtime_fixture(monkeypatch)
    body = json.dumps(
        {"expected_revision": 0, "skeleton": skeleton},
        separators=(",", ":"),
    ).encode("utf-8")
    nonce = encode_base64url(b"runtime-nonce-002")
    headers = _signed_headers(runtime_id, body, nonce)
    headers["x-mhr-signature"] = encode_base64url(b"\x00" * 32)
    response = client.post(
        f"/api/v1/mhr-runtime/{runtime_id}/frames",
        content=body,
        headers=headers,
    )
    assert response.status_code == 401

    with SessionLocal() as db:
        assert db.query(MhrRuntimeNonceRecord).filter_by(
            runtime_id=runtime_id, nonce=nonce
        ).count() == 0
