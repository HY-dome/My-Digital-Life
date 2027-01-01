import base64
import hashlib
import json
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_execution_authorization import (
    MhrExecutionAuthorizationError,
    bind_mhr_rig_review_credential,
    require_mhr_execution_credential,
)
from app.ai.mhr_review_credentials import (
    MhrReviewCredentialKeyring,
    issue_review_credential,
)
from app.ai.mhr_trusted_assets import MhrTrustedAssetStore, register_trusted_asset
from app.database import Base
from app.models import (
    BodyRigRecord,
    LifeRecord,
    MhrMappingReviewRecord,
    SimulationSessionRecord,
    UserRecord,
    WorldObjectRecord,
)


@pytest.fixture
def bundle(tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    secret = b"mhr-review-binding-test-secret-32b"
    keyring = MhrReviewCredentialKeyring(active_key_id="test-key", keys={"test-key": secret})
    store = MhrTrustedAssetStore(tmp_path / "trusted-assets")
    with factory() as db:
        db.add(UserRecord(
            user_id="owner", username="owner", password_hash="fixture", is_active=True,
        ))
        db.flush()
        db.add(LifeRecord(entity_id="life-1", owner_user_id="owner"))
        db.flush()
        db.add(SimulationSessionRecord(
            simulation_id="sim-1", entity_id="life-1", scene_name="fixture",
            status="running", seed=1, world_state={},
        ))
        db.flush()
        db.add(WorldObjectRecord(
            object_id="object-1", simulation_id="sim-1", entity_id="life-1",
            kind="agent", name="fixture", properties={}, position={},
        ))
        db.flush()

        assets = {}
        target_joints = [{
            "name": "body_world" if index == 0 else f"joint_{index}",
            "parentIndex": -1 if index == 0 else index - 1,
            "position": [0, 0, 0],
            "quaternion": [0, 0, 0, 1],
            "scale": [1, 1, 1],
        } for index in range(127)]
        target_rig_content = json.dumps({
            "joints": target_joints,
            "roundtrip_validation": {"status": "passed", "joint_count": 127},
        }, separators=(",", ":")).encode("utf-8")
        for kind, content in (
            ("source_model", b"source-model"),
            ("reference_pose", b"reference-pose"),
            ("target_rig", target_rig_content),
            ("metadata", b"export-metadata"),
        ):
            assets[kind] = register_trusted_asset(
                db, store, entity_id="life-1", uploader_user_id="owner",
                asset_kind=kind, content=content,
            )
        document = "{}"
        review = MhrMappingReviewRecord(
            review_id=str(uuid4()), entity_id="life-1", model_family="MHR test",
            document_revision=1, decision="approved",
            mapping_document_json=document,
            mapping_document_sha256=hashlib.sha256(document.encode()).hexdigest(),
            source_model_sha256=assets["source_model"].sha256,
            source_reference_pose_sha256=assets["reference_pose"].sha256,
            target_rig_sha256=assets["target_rig"].sha256,
            metadata_revision="metadata-1",
            source_model_asset_id=assets["source_model"].asset_id,
            reference_pose_asset_id=assets["reference_pose"].asset_id,
            target_rig_asset_id=assets["target_rig"].asset_id,
            metadata_asset_id=assets["metadata"].asset_id,
            submitted_by="owner",
        )
        db.add(review)
        db.flush()
        credential = issue_review_credential(
            db, review=review, verified_assets=assets, keyring=keyring,
            ttl=timedelta(days=1),
        )
        rig = BodyRigRecord(
            rig_id="rig-1", simulation_id="sim-1", entity_id="life-1",
            object_id="object-1", rig_format="mhr_global_converted_v1", joint_count=127,
            hierarchy=[{
                "index": index,
                "name": "body_world" if index == 0 else f"joint_{index}",
                "parent_index": -1 if index == 0 else index - 1,
            } for index in range(127)],
            rest_pose=[{
                "local_position_m": [0, 0, 0],
                "local_rotation_xyzw": [0, 0, 0, 1],
                "local_scale": 1.0,
            } for _ in range(127)],
            joint_limits={},
        )
        db.add(rig)
        db.commit()
        yield {
            "db": db, "engine": engine, "keyring": keyring, "store": store,
            "assets": assets, "review": review, "credential": credential, "rig": rig,
            "tmp_path": tmp_path,
        }
    engine.dispose()


def test_bind_mhr_rig_to_signed_review_credential_once(bundle):
    result = bind_mhr_rig_review_credential(
        bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
        credential_id=bundle["credential"].credential_id,
        keyring=bundle["keyring"], asset_store=bundle["store"],
    )
    assert result.mapping_review_id == bundle["review"].review_id
    assert result.mapping_credential_id == bundle["credential"].credential_id
    assert result.target_rig_asset_id == bundle["assets"]["target_rig"].asset_id
    assert result.target_rig_asset_sha256 == bundle["assets"]["target_rig"].sha256
    assert len(result.rig_definition_sha256) == 64

    with pytest.raises(MhrExecutionAuthorizationError, match="不可覆盖"):
        bind_mhr_rig_review_credential(
            bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
            credential_id=bundle["credential"].credential_id,
            keyring=bundle["keyring"], asset_store=bundle["store"],
        )


def test_binding_rejects_revoked_credential(bundle):
    bundle["credential"].status = "revoked"
    bundle["db"].commit()
    with pytest.raises(MhrExecutionAuthorizationError, match="凭证验证失败"):
        bind_mhr_rig_review_credential(
            bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
            credential_id=bundle["credential"].credential_id,
            keyring=bundle["keyring"], asset_store=bundle["store"],
        )


def test_binding_rejects_superseded_target_rig_asset(bundle):
    register_trusted_asset(
        bundle["db"], bundle["store"], entity_id="life-1", uploader_user_id="owner",
        asset_kind="target_rig", content=b"replacement-target-rig",
    )
    bundle["db"].commit()
    with pytest.raises(MhrExecutionAuthorizationError, match="target_rig 可信资产复核失败"):
        bind_mhr_rig_review_credential(
            bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
            credential_id=bundle["credential"].credential_id,
            keyring=bundle["keyring"], asset_store=bundle["store"],
        )


def test_execution_gate_verifies_binding_then_stays_closed_for_missing_action_registry(bundle, monkeypatch):
    bind_mhr_rig_review_credential(
        bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
        credential_id=bundle["credential"].credential_id,
        keyring=bundle["keyring"], asset_store=bundle["store"],
    )
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(bundle["tmp_path"] / "trusted-assets"))
    monkeypatch.setenv("MHR_REVIEW_CREDENTIAL_HMAC_KEYRING_JSON", json.dumps({
        "active_key_id": "test-key",
        "keys": [{
            "key_id": "test-key",
            "secret_base64": base64.b64encode(bundle["keyring"].keys["test-key"]).decode("ascii"),
        }],
    }))
    with pytest.raises(MhrExecutionAuthorizationError, match="动作需求清单"):
        require_mhr_execution_credential(
            bundle["db"], entity_id="life-1", rig_id="rig-1",
        )


def test_execution_gate_rejects_changed_rig_definition(bundle, monkeypatch):
    bind_mhr_rig_review_credential(
        bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
        credential_id=bundle["credential"].credential_id,
        keyring=bundle["keyring"], asset_store=bundle["store"],
    )
    bundle["rig"].rest_pose[1] = {
        "local_position_m": [1, 0, 0],
        "local_rotation_xyzw": [0, 0, 0, 1],
        "local_scale": 1.0,
    }
    bundle["db"].commit()
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(bundle["tmp_path"] / "trusted-assets"))
    monkeypatch.setenv("MHR_REVIEW_CREDENTIAL_HMAC_KEYRING_JSON", json.dumps({
        "active_key_id": "test-key",
        "keys": [{
            "key_id": "test-key",
            "secret_base64": base64.b64encode(bundle["keyring"].keys["test-key"]).decode("ascii"),
        }],
    }))
    with pytest.raises(MhrExecutionAuthorizationError, match="目标 Rig 资产与已注册 Rig"):
        require_mhr_execution_credential(
            bundle["db"], entity_id="life-1", rig_id="rig-1",
        )


def test_binding_rejects_rig_that_does_not_match_trusted_rest_rig_asset(bundle):
    bundle["rig"].hierarchy = [{"index": 0, "name": "forged-root", "parent_index": -1}]
    bundle["db"].commit()
    with pytest.raises(MhrExecutionAuthorizationError, match="目标 Rig 资产与已注册 Rig"):
        bind_mhr_rig_review_credential(
            bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
            credential_id=bundle["credential"].credential_id,
            keyring=bundle["keyring"], asset_store=bundle["store"],
        )


def test_execution_gate_rejects_rest_pose_changed_from_trusted_asset(bundle, monkeypatch):
    bind_mhr_rig_review_credential(
        bundle["db"], entity_id="life-1", simulation_id="sim-1", rig_id="rig-1",
        credential_id=bundle["credential"].credential_id,
        keyring=bundle["keyring"], asset_store=bundle["store"],
    )
    bundle["rig"].rest_pose[1] = {
        "local_position_m": [0.01, 0, 0],
        "local_rotation_xyzw": [0, 0, 0, 1],
        "local_scale": 1.0,
    }
    bundle["db"].commit()
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(bundle["tmp_path"] / "trusted-assets"))
    monkeypatch.setenv("MHR_REVIEW_CREDENTIAL_HMAC_KEYRING_JSON", json.dumps({
        "active_key_id": "test-key",
        "keys": [{
            "key_id": "test-key",
            "secret_base64": base64.b64encode(bundle["keyring"].keys["test-key"]).decode("ascii"),
        }],
    }))
    with pytest.raises(MhrExecutionAuthorizationError, match="目标 Rig 资产与已注册 Rig"):
        require_mhr_execution_credential(bundle["db"], entity_id="life-1", rig_id="rig-1")
