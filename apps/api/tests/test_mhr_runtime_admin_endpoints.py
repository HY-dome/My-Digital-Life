import base64
import hashlib
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from app.ai.body_kinematics import register_mhr_body_rig
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import SessionLocal
from app.main import app
from app.models import MhrRuntimeAuditEventRecord, MhrRuntimeKeyRecord, MhrRuntimePrincipalRecord

client = TestClient(app)
BOOTSTRAP = "runtime-admin-endpoint-bootstrap-secret-32-bytes"
OWNER_PASSWORD = "runtime-admin-owner-password-long-enough"
ADMIN_TOKEN = "runtime-admin-endpoint-token-" + "q" * 40
RUNTIME_SECRET = b"runtime-admin-endpoint-hmac-secret-" + b"z" * 16


def _owner_headers(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "runtime-admin-owner-" + uuid4().hex[:12]
    registered = client.post(
        "/api/v1/auth/register",
        json={"bootstrap_token": BOOTSTRAP, "username": username, "password": OWNER_PASSWORD},
    )
    assert registered.status_code == 200, registered.text
    logged_in = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": OWNER_PASSWORD},
    )
    assert logged_in.status_code == 200, logged_in.text
    return {"Authorization": f"Bearer {logged_in.json()['access_token']}"}


def _owned_mhr_life(monkeypatch):
    owner_headers = _owner_headers(monkeypatch)
    created = client.post("/api/v1/life", headers=owner_headers)
    assert created.status_code == 200, created.text
    entity_id = created.json()["entity_id"]
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="runtime-admin-provision",
            seed=31, world_state={},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="runtime-admin-provision-body",
        )
        skeleton = {
            "space": "global", "coordinate_units": "meters",
            "quaternion_order": "xyzw",
            "scale_semantics": "uniform_multiplicative", "joint_count": 1,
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
        db.commit()
    return owner_headers, entity_id, simulation["simulation_id"], rig["rig_id"]


def _admin_headers(owner_headers, monkeypatch, token=ADMIN_TOKEN):
    monkeypatch.setenv(
        "MHR_RUNTIME_ADMIN_KEYRING_JSON",
        json.dumps([{
            "operator_id": "operator-test-admin",
            "token_sha256": hashlib.sha256(ADMIN_TOKEN.encode()).hexdigest(),
        }]),
    )
    return {
        **owner_headers,
        "x-mhr-runtime-admin-authorization": f"Bearer {token}",
    }


def test_runtime_admin_principal_requires_dedicated_admin_and_life_owner(monkeypatch):
    owner_headers, entity_id, simulation_id, rig_id = _owned_mhr_life(monkeypatch)
    url = f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals"
    payload = {"simulation_id": simulation_id, "rig_id": rig_id, "scopes": ["pose_frame:write"]}

    monkeypatch.setenv(
        "MHR_RUNTIME_ADMIN_KEYRING_JSON",
        json.dumps([{
            "operator_id": "operator-test-admin",
            "token_sha256": hashlib.sha256(ADMIN_TOKEN.encode()).hexdigest(),
        }]),
    )
    missing_admin = client.post(url, headers=owner_headers, json=payload)
    assert missing_admin.status_code == 401

    admin_headers = _admin_headers(owner_headers, monkeypatch)
    created = client.post(url, headers=admin_headers, json=payload)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["runtime_id"].startswith("mhr-")
    assert body["scopes"] == ["pose_frame:write"]

    with SessionLocal() as db:
        principal = db.get(MhrRuntimePrincipalRecord, body["runtime_id"])
        event = db.query(MhrRuntimeAuditEventRecord).filter_by(
            runtime_id=body["runtime_id"], action="principal_registered"
        ).one()
        assert principal.status == "active"
        assert event.actor_type == "admin_operator"
        assert event.actor_id == "operator-test-admin"


def test_runtime_admin_key_registration_uses_deployment_secret_and_never_returns_it(monkeypatch):
    owner_headers, entity_id, simulation_id, rig_id = _owned_mhr_life(monkeypatch)
    admin_headers = _admin_headers(owner_headers, monkeypatch)
    created = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals",
        headers=admin_headers,
        json={"simulation_id": simulation_id, "rig_id": rig_id, "scopes": ["pose_frame:write"]},
    )
    assert created.status_code == 201, created.text
    runtime_id = created.json()["runtime_id"]
    monkeypatch.setenv(
        "MHR_RUNTIME_HMAC_KEYRING_JSON",
        json.dumps([{
            "runtime_id": runtime_id,
            "key_id": "key-v1",
            "secret_base64": base64.b64encode(RUNTIME_SECRET).decode("ascii"),
        }]),
    )

    response = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys",
        headers=admin_headers,
        json={"key_id": "key-v1"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["secret_fingerprint"] == hashlib.sha256(RUNTIME_SECRET).hexdigest()
    assert RUNTIME_SECRET.decode("utf-8") not in response.text
    with SessionLocal() as db:
        key = db.query(MhrRuntimeKeyRecord).filter_by(
            runtime_id=runtime_id, key_id="key-v1"
        ).one()
        event = db.query(MhrRuntimeAuditEventRecord).filter_by(
            runtime_id=runtime_id, action="key_registered"
        ).one()
        assert key.secret_fingerprint == hashlib.sha256(RUNTIME_SECRET).hexdigest()
        assert event.actor_id == "operator-test-admin"


def test_runtime_admin_rejects_ownerless_life_and_invalid_admin_keyring(monkeypatch):
    owner_headers = _owner_headers(monkeypatch)
    with SessionLocal() as db:
        from app.models import LifeRecord
        life = LifeRecord(entity_id="ownerless-" + uuid4().hex, owner_user_id=None)
        db.add(life)
        db.commit()
        entity_id = life.entity_id
    admin_headers = _admin_headers(owner_headers, monkeypatch)
    response = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals",
        headers=admin_headers,
        json={"simulation_id": "sim-missing", "rig_id": "rig-missing", "scopes": ["pose_frame:write"]},
    )
    assert response.status_code == 403

    monkeypatch.setenv("MHR_RUNTIME_ADMIN_KEYRING_JSON", "{")
    invalid_config = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals",
        headers=admin_headers,
        json={"simulation_id": "sim-missing", "rig_id": "rig-missing", "scopes": ["pose_frame:write"]},
    )
    assert invalid_config.status_code == 503


def test_runtime_admin_revocation_and_foreign_owner_isolation(monkeypatch):
    owner_headers, entity_id, simulation_id, rig_id = _owned_mhr_life(monkeypatch)
    admin_headers = _admin_headers(owner_headers, monkeypatch)
    created = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals",
        headers=admin_headers,
        json={"simulation_id": simulation_id, "rig_id": rig_id, "scopes": ["pose_frame:write"]},
    )
    assert created.status_code == 201, created.text
    runtime_id = created.json()["runtime_id"]

    foreign_headers = _owner_headers(monkeypatch)
    foreign_request_headers = {
        **foreign_headers,
        "x-mhr-runtime-admin-authorization": admin_headers["x-mhr-runtime-admin-authorization"],
    }
    foreign = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/revoke",
        headers=foreign_request_headers,
        json={"reason": "foreign owner must not revoke"},
    )
    assert foreign.status_code == 404

    monkeypatch.setenv(
        "MHR_RUNTIME_HMAC_KEYRING_JSON",
        json.dumps([{
            "runtime_id": runtime_id,
            "key_id": "key-revoke-v1",
            "secret_base64": base64.b64encode(RUNTIME_SECRET).decode("ascii"),
        }]),
    )
    key_created = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys",
        headers=admin_headers,
        json={"key_id": "key-revoke-v1"},
    )
    assert key_created.status_code == 201, key_created.text

    key_revoked = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys/key-revoke-v1/revoke",
        headers=admin_headers,
        json={"reason": "完成密钥轮换，撤销旧版本"},
    )
    assert key_revoked.status_code == 200, key_revoked.text
    assert key_revoked.json()["status"] == "revoked"

    principal_revoked = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/revoke",
        headers=admin_headers,
        json={"reason": "Runtime 主体退役"},
    )
    assert principal_revoked.status_code == 200, principal_revoked.text
    assert principal_revoked.json()["status"] == "revoked"

    with SessionLocal() as db:
        principal = db.get(MhrRuntimePrincipalRecord, runtime_id)
        key = db.query(MhrRuntimeKeyRecord).filter_by(
            runtime_id=runtime_id, key_id="key-revoke-v1"
        ).one()
        actions = {
            event.action: event
            for event in db.query(MhrRuntimeAuditEventRecord).filter_by(runtime_id=runtime_id).all()
        }
        assert principal.status == "revoked"
        assert key.status == "revoked"
        assert actions["key_revoked"].actor_id == "operator-test-admin"
        assert actions["principal_revoked"].actor_id == "operator-test-admin"


def test_runtime_admin_rejects_scope_escalation(monkeypatch):
    owner_headers, entity_id, simulation_id, rig_id = _owned_mhr_life(monkeypatch)
    admin_headers = _admin_headers(owner_headers, monkeypatch)
    response = client.post(
        f"/api/v1/mhr-runtime-admin/lives/{entity_id}/principals",
        headers=admin_headers,
        json={"simulation_id": simulation_id, "rig_id": rig_id, "scopes": ["action:execute"]},
    )
    assert response.status_code == 422
