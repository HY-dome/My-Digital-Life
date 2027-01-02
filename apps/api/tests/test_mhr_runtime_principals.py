from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_runtime_principals import (
    MhrRuntimePrincipalError,
    register_runtime_key,
    register_runtime_principal,
    consume_runtime_nonce,
    purge_expired_runtime_nonces,
    resolve_active_runtime_credential,
    revoke_runtime_key,
    revoke_runtime_principal,
)
from app.ai.body_kinematics import register_mhr_body_rig
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import Base
from app.models import LifeRecord, MhrRuntimeAuditEventRecord, MhrRuntimeKeyRecord, UserRecord


NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
SECRET_V1 = b"runtime-test-secret-v1-" + b"x" * 16
SECRET_V2 = b"runtime-test-secret-v2-" + b"y" * 16


@pytest.fixture
def runtime_db():
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add(UserRecord(user_id="owner", username="owner", password_hash="x", is_active=True))
        db.flush()
        db.add(LifeRecord(entity_id="life-1", owner_user_id="owner"))
        db.flush()
        simulation = create_simulation(
            db, entity_id="life-1", scene_name="runtime-auth-fixture",
            seed=7, world_state={},
        )
        agent = add_world_object(
            db, entity_id="life-1", simulation_id=simulation["simulation_id"],
            kind="agent", name="runtime-auth-body",
        )
        half = 2 ** -0.5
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
            db, entity_id="life-1", simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], skeleton=skeleton,
        )
        db.commit()
        yield db, simulation["simulation_id"], rig["rig_id"]
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def register_fixture_principal(db, simulation_id, rig_id, **overrides):
    values = {
        "runtime_id": "runtime-1",
        "entity_id": "life-1",
        "simulation_id": simulation_id,
        "rig_id": rig_id,
        "scopes": ["pose_frame:write"],
        "actor_type": "system_provisioner",
        "actor_id": "test-provisioner",
        "now": NOW,
    }
    values.update(overrides)
    return register_runtime_principal(db, **values)


def test_principal_must_bind_same_life_simulation_and_mhr_rig(runtime_db):
    db, simulation_id, rig_id = runtime_db
    principal = register_fixture_principal(db, simulation_id, rig_id)
    assert principal.entity_id == "life-1"
    assert principal.simulation_id == simulation_id
    assert principal.rig_id == rig_id
    assert principal.scopes == ["pose_frame:write"]
    with pytest.raises(MhrRuntimePrincipalError, match="Simulation 不属于"):
        register_runtime_principal(
            db, runtime_id="runtime-cross-life", entity_id="life-1",
            simulation_id="unknown-simulation", rig_id=rig_id,
            scopes=["pose_frame:write"], actor_type="system_provisioner", actor_id="test-provisioner", now=NOW,
        )


@pytest.mark.parametrize("scopes", [[], ["body_action:execute"], ["pose_frame:write", "pose_frame:write"]])
def test_principal_rejects_empty_unsupported_or_duplicate_scopes(runtime_db, scopes):
    db, simulation_id, rig_id = runtime_db
    with pytest.raises(MhrRuntimePrincipalError):
        register_fixture_principal(db, simulation_id, rig_id, scopes=scopes)


def test_runtime_key_registration_stores_only_fingerprint_and_allows_rotation(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    first = register_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW
    )
    second = register_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v2", secret=SECRET_V2, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW
    )
    assert first.secret_fingerprint != second.secret_fingerprint
    assert not hasattr(first, "secret")
    assert not hasattr(first, "secret_base64")
    with pytest.raises(MhrRuntimePrincipalError, match="key_id 已登记"):
        register_runtime_key(
            db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V2, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW
        )


def test_resolve_active_credential_checks_scope_and_fingerprint(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    register_runtime_key(db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW)
    principal, key = resolve_active_runtime_credential(
        db, runtime_id="runtime-1", key_id="key-v1",
        secret=SECRET_V1, required_scope="pose_frame:write", now=NOW,
    )
    assert principal.runtime_id == "runtime-1"
    assert key.key_id == "key-v1"
    with pytest.raises(MhrRuntimePrincipalError, match="指纹不匹配"):
        resolve_active_runtime_credential(
            db, runtime_id="runtime-1", key_id="key-v1",
            secret=SECRET_V2, required_scope="pose_frame:write", now=NOW,
        )
    with pytest.raises(MhrRuntimePrincipalError, match="未获所需"):
        resolve_active_runtime_credential(
            db, runtime_id="runtime-1", key_id="key-v1",
            secret=SECRET_V1, required_scope="body_action:execute", now=NOW,
        )


def test_expired_principal_and_key_are_rejected(runtime_db):
    db, simulation_id, rig_id = runtime_db
    principal = register_fixture_principal(
        db, simulation_id, rig_id, expires_at=NOW + timedelta(hours=1)
    )
    principal.expires_at = NOW - timedelta(seconds=1)
    db.flush()
    with pytest.raises(MhrRuntimePrincipalError, match="已过期"):
        register_runtime_key(
            db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW
        )


def test_key_revocation_is_immediate_but_other_rotation_key_remains_active(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    register_runtime_key(db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW)
    register_runtime_key(db, runtime_id="runtime-1", key_id="key-v2", secret=SECRET_V2, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW)
    revoke_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v1", reason="泄露演练", actor_type="system_provisioner", actor_id="test-provisioner", now=NOW
    )
    with pytest.raises(MhrRuntimePrincipalError, match="已撤销"):
        resolve_active_runtime_credential(
            db, runtime_id="runtime-1", key_id="key-v1",
            secret=SECRET_V1, required_scope="pose_frame:write", now=NOW,
        )
    assert resolve_active_runtime_credential(
        db, runtime_id="runtime-1", key_id="key-v2",
        secret=SECRET_V2, required_scope="pose_frame:write", now=NOW,
    )[1].key_id == "key-v2"


def test_principal_revocation_blocks_every_key(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    register_runtime_key(db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1, actor_type="system_provisioner", actor_id="test-provisioner", now=NOW)
    revoke_runtime_principal(
        db, runtime_id="runtime-1", reason="主体下线", actor_type="system_provisioner", actor_id="test-provisioner", now=NOW
    )
    with pytest.raises(MhrRuntimePrincipalError, match="不存在或已撤销"):
        resolve_active_runtime_credential(
            db, runtime_id="runtime-1", key_id="key-v1",
            secret=SECRET_V1, required_scope="pose_frame:write", now=NOW,
        )


def test_expired_key_is_rejected(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    register_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1, actor_type="system_provisioner", actor_id="test-provisioner",
        expires_at=NOW - timedelta(seconds=1), now=NOW - timedelta(days=1),
    )
    with pytest.raises(MhrRuntimePrincipalError, match="密钥版本已过期"):
        resolve_active_runtime_credential(
            db, runtime_id="runtime-1", key_id="key-v1",
            secret=SECRET_V1, required_scope="pose_frame:write", now=NOW,
        )



def test_lifecycle_events_are_appended_with_actor_and_no_secret(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    register_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1,
        actor_type="system_provisioner", actor_id="test-provisioner", now=NOW,
    )
    revoke_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v1", reason="轮换结束",
        actor_type="system_provisioner", actor_id="test-provisioner", now=NOW,
    )
    db.commit()
    events = db.query(MhrRuntimeAuditEventRecord).order_by(
        MhrRuntimeAuditEventRecord.created_at,
        MhrRuntimeAuditEventRecord.action,
    ).all()
    assert {event.action for event in events} == {
        "principal_registered", "key_registered", "key_revoked"
    }
    assert all(event.actor_type == "system_provisioner" for event in events)
    assert all(event.actor_id == "test-provisioner" for event in events)
    assert all(SECRET_V1.decode("utf-8") not in str(event.details) for event in events)
    revoked_event = next(event for event in events if event.action == "key_revoked")
    assert revoked_event.reason == "轮换结束"


def test_lifecycle_audit_events_rollback_with_runtime_mutations(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    register_runtime_key(
        db, runtime_id="runtime-1", key_id="key-v1", secret=SECRET_V1,
        actor_type="system_provisioner", actor_id="test-provisioner", now=NOW,
    )
    db.rollback()
    assert db.query(MhrRuntimeAuditEventRecord).count() == 0
    from app.models import MhrRuntimePrincipalRecord
    assert db.query(MhrRuntimePrincipalRecord).filter_by(
        runtime_id="runtime-1"
    ).count() == 0


def test_principal_revocation_is_recorded_in_lifecycle_audit(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    revoke_runtime_principal(
        db, runtime_id="runtime-1", reason="服务实例退役",
        actor_type="admin_operator", actor_id="operator-42", now=NOW,
    )
    db.commit()
    events = db.query(MhrRuntimeAuditEventRecord).filter_by(
        action="principal_revoked"
    ).all()
    assert len(events) == 1
    assert events[0].actor_type == "admin_operator"
    assert events[0].actor_id == "operator-42"
    assert events[0].reason == "服务实例退役"


def test_invalid_audit_actor_cannot_create_runtime_principal(runtime_db):
    db, simulation_id, rig_id = runtime_db
    with pytest.raises(MhrRuntimePrincipalError, match="审计主体类型"):
        register_runtime_principal(
            db, runtime_id="runtime-invalid-actor", entity_id="life-1",
            simulation_id=simulation_id, rig_id=rig_id,
            scopes=["pose_frame:write"], actor_type="runtime_service",
            actor_id="runtime-1", now=NOW,
        )
    from app.models import MhrRuntimePrincipalRecord
    assert db.query(MhrRuntimePrincipalRecord).filter_by(
        runtime_id="runtime-invalid-actor"
    ).count() == 0


def test_nonce_is_single_use_and_database_unique_constraint_rejects_replay(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    nonce = "A" * 22
    consume_runtime_nonce(
        db, runtime_id="runtime-1", key_id="key-v1", nonce=nonce,
        request_sha256="a" * 64, now=NOW,
    )
    db.commit()
    with pytest.raises(MhrRuntimePrincipalError, match="拒绝重放"):
        consume_runtime_nonce(
            db, runtime_id="runtime-1", key_id="key-v1", nonce=nonce,
            request_sha256="b" * 64, now=NOW,
        )
    db.rollback()


def test_same_nonce_isolated_between_distinct_runtime_principals(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id, runtime_id="runtime-1")
    register_fixture_principal(db, simulation_id, rig_id, runtime_id="runtime-2")
    nonce = "E" * 22
    for runtime_id in ("runtime-1", "runtime-2"):
        consume_runtime_nonce(
            db, runtime_id=runtime_id, key_id="key-v1", nonce=nonce,
            request_sha256="f" * 64, now=NOW,
        )
    db.commit()
    from app.models import MhrRuntimeNonceRecord
    assert db.query(MhrRuntimeNonceRecord).filter_by(nonce=nonce).count() == 2


def test_nonce_consumption_rolls_back_with_callers_pose_transaction(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    nonce = "B" * 22
    consume_runtime_nonce(
        db, runtime_id="runtime-1", key_id="key-v1", nonce=nonce,
        request_sha256="c" * 64, now=NOW,
    )
    db.rollback()
    from app.models import MhrRuntimeNonceRecord
    assert db.query(MhrRuntimeNonceRecord).filter_by(
        runtime_id="runtime-1", nonce=nonce
    ).count() == 0


def test_expired_nonce_cleanup_only_removes_expired_records(runtime_db):
    db, simulation_id, rig_id = runtime_db
    register_fixture_principal(db, simulation_id, rig_id)
    consume_runtime_nonce(
        db, runtime_id="runtime-1", key_id="key-v1", nonce="C" * 22,
        request_sha256="d" * 64, now=NOW - timedelta(seconds=601),
    )
    consume_runtime_nonce(
        db, runtime_id="runtime-1", key_id="key-v1", nonce="D" * 22,
        request_sha256="e" * 64, now=NOW,
    )
    db.commit()
    removed = purge_expired_runtime_nonces(db, now=NOW)
    db.commit()
    from app.models import MhrRuntimeNonceRecord
    assert removed == 1
    remaining = db.query(MhrRuntimeNonceRecord).all()
    assert [item.nonce for item in remaining] == ["D" * 22]
