import hashlib
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_mapping_review_decisions import (
    MhrMappingReviewDecisionError,
    decide_mapping_review,
)
from app.database import Base
from app.ai.mhr_trusted_assets import MhrTrustedAssetStore, register_trusted_asset
from app.ai.mhr_review_credentials import MhrReviewCredentialKeyring, verify_review_credential
from app.models import MhrTrustedAssetRecord
from app.models import (
    LifeRecord,
    MhrMappingReviewEventRecord,
    MhrMappingReviewRecord,
    MhrReviewerGrantRecord,
    UserRecord,
)


@pytest.fixture
def db_session(tmp_path):
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    asset_store = MhrTrustedAssetStore(tmp_path / "trusted-assets")
    credential_keyring = MhrReviewCredentialKeyring.from_json(json.dumps({
        "active_key_id": "test-k1",
        "keys": [{"key_id": "test-k1", "secret_base64": __import__("base64").b64encode(b"test-review-credential-key-32-bytes!!").decode("ascii")}],
    }))
    with factory() as session:
        session.add_all([
            UserRecord(user_id="owner", username="owner", password_hash="x", is_active=True),
            UserRecord(user_id="reviewer", username="reviewer", password_hash="x", is_active=True),
        ])
        session.flush()
        session.add(LifeRecord(entity_id="life-1", owner_user_id="owner"))
        session.flush()
        session.info["mhr_trusted_asset_store"] = asset_store
        session.info["mhr_review_credential_keyring"] = credential_keyring
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def document_with_mapping(source_sha256="b" * 64):
    joints = [{
        "index": index,
        "name": f"joint-{index}",
        "parent_index": -1 if index == 0 else 0,
        "parent_name": None if index == 0 else "joint-0",
        "position": [0.0, 0.0, 0.0],
        "quaternion": [0.0, 0.0, 0.0, 1.0],
        "scale": [1.0, 1.0, 1.0],
    } for index in range(127)]
    return {
        "schema_version": 1,
        "source_model": {"name": "MS-Human-700", "version": "fixture", "model_file": "model.xml", "commit": "a" * 40, "sha256": source_sha256},
        "source_reference_pose": "first_exported_keyframe_requires_review",
        "target_rig": {"joint_count": 127, "joints": joints},
        "source_body_inventory": [
            {"bodyName": "world", "parentBodyName": None, "jointNames": [], "restLocalPositionM": [0, 0, 0], "restLocalQuaternion": [0, 0, 0, 1], "disposition": "pending_manual_review", "review_reason": "root"},
            {"bodyName": "torso", "parentBodyName": "world", "jointNames": ["torso_joint"], "restLocalPositionM": [0, 0, 0], "restLocalQuaternion": [0, 0, 0, 1], "disposition": "pending_manual_review", "review_reason": "reviewed"},
        ],
        "mappings": [{
            "sourceBodyName": "torso",
            "sourceParentBodyName": "world",
            "targetMhrJointName": "joint-1",
            "targetParentMhrJointName": "joint-0",
            "sourceParentToTargetParentBasis": [0, 0, 0, 1],
            "sourceJointToTargetJointBasis": [0, 0, 0, 1],
            "translationScale": 1.0,
            "allowTranslation": False,
            "evidence": {"sourceName": "fixture", "sourceVersion": "1", "sourceLocator": "test", "method": "manual", "reviewedAt": "2026-12-30T00:00:00Z", "reviewer": "reviewer", "status": "verified"},
            "validationStatus": "passed",
            "validationNotes": ["independent fixture validation"],
        }],
        "explicitly_unmapped_bodies": [],
    }


def add_review(db_session, *, document=None, decision="pending"):
    assets = {}
    for kind in ("source_model", "reference_pose", "target_rig", "metadata"):
        assets[kind] = register_trusted_asset(db_session, db_session.info["mhr_trusted_asset_store"], entity_id="life-1", uploader_user_id="owner", asset_kind=kind, content=(kind + "-decision-fixture").encode())
    if document is None:
        document = document_with_mapping(assets["source_model"].sha256)
    elif document["source_model"].get("sha256") == "b" * 64:
        document["source_model"]["sha256"] = assets["source_model"].sha256
    document["provenance"] = {
        "mujoco_trajectory_sha256": assets["reference_pose"].sha256,
        "mhr_rest_rig_sha256": assets["target_rig"].sha256,
        "mhr_export_report_sha256": assets["metadata"].sha256,
    }
    raw = json.dumps(document, separators=(",", ":"))
    review = MhrMappingReviewRecord(
        review_id="review-1", entity_id="life-1", model_family="MHR v1.2.2", document_revision=1, decision=decision, mapping_document_json=raw,
        mapping_document_sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(), source_model_sha256=assets["source_model"].sha256,
        source_reference_pose_sha256=assets["reference_pose"].sha256, target_rig_sha256=assets["target_rig"].sha256, metadata_revision="runtime-v1",
        source_model_asset_id=assets["source_model"].asset_id, reference_pose_asset_id=assets["reference_pose"].asset_id,
        target_rig_asset_id=assets["target_rig"].asset_id, metadata_asset_id=assets["metadata"].asset_id, submitted_by="owner",
    )
    db_session.add(review)
    db_session.flush()
    db_session.add(MhrMappingReviewEventRecord(event_id="event-1", review_id="review-1", event_sequence=1, event_type="submitted", actor_user_id="owner", note="submitted"))
    db_session.add(MhrReviewerGrantRecord(grant_id="grant-1", user_id="reviewer", model_family="MHR v1.2.2", status="active", granted_by="owner", grant_reason="test grant", created_at=datetime.now(timezone.utc)))
    db_session.commit()
    return review

def test_independent_authorized_reviewer_can_approve_and_event_is_appended(db_session):
    add_review(db_session)
    review = decide_mapping_review(
        db_session, review_id="review-1", entity_id="life-1", reviewer_user_id="reviewer",
        decision="approved", note="mapping checked",
    )
    db_session.commit()
    assert review.decision == "approved"
    events = db_session.query(MhrMappingReviewEventRecord).filter_by(review_id="review-1").order_by(MhrMappingReviewEventRecord.event_sequence).all()
    assert [event.event_type for event in events] == ["submitted", "approved"]
    assert events[1].actor_user_id == "reviewer"
    from app.models import MhrReviewCredentialRecord
    credential = db_session.query(MhrReviewCredentialRecord).filter_by(review_id="review-1").one()
    payload = verify_review_credential(credential, db_session.info["mhr_review_credential_keyring"])
    assert payload["review_id"] == "review-1"
    assert payload["decision"] == "approved"
    assert set(payload["asset_bindings"]) == {"source_model", "reference_pose", "target_rig", "metadata"}


def test_submitter_cannot_review_own_mapping(db_session):
    add_review(db_session)
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(db_session, review_id="review-1", entity_id="life-1", reviewer_user_id="owner", decision="rejected", note="self review")


def test_reviewer_without_active_grant_cannot_decide(db_session):
    add_review(db_session)
    grant = db_session.get(MhrReviewerGrantRecord, "grant-1")
    db_session.delete(grant)
    db_session.commit()
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(db_session, review_id="review-1", entity_id="life-1", reviewer_user_id="reviewer", decision="rejected", note="no grant")


def test_approval_requires_at_least_one_mapping(db_session):
    document = document_with_mapping()
    document["mappings"] = []
    document["explicitly_unmapped_bodies"] = [{"sourceBodyName": "torso", "reason": "not mapped"}]
    add_review(db_session, document=document)
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(db_session, review_id="review-1", entity_id="life-1", reviewer_user_id="reviewer", decision="approved", note="empty")


def test_rejected_review_cannot_be_decided_twice(db_session):
    add_review(db_session)
    decide_mapping_review(db_session, review_id="review-1", entity_id="life-1", reviewer_user_id="reviewer", decision="rejected", note="not ready")
    db_session.commit()
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(db_session, review_id="review-1", entity_id="life-1", reviewer_user_id="reviewer", decision="approved", note="second decision")


def test_inactive_reviewer_account_cannot_decide(db_session):
    add_review(db_session)
    reviewer = db_session.get(UserRecord, "reviewer")
    reviewer.is_active = False
    db_session.commit()
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="rejected", note="inactive",
        )


def test_review_cannot_be_decided_through_another_entity_id(db_session):
    add_review(db_session)
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-other",
            reviewer_user_id="reviewer", decision="rejected", note="wrong entity",
        )


def test_approval_rejects_tampered_mapping_document_digest(db_session):
    add_review(db_session)
    review = db_session.get(MhrMappingReviewRecord, "review-1")
    review.mapping_document_json += " "
    db_session.commit()
    with pytest.raises(MhrMappingReviewDecisionError) as error:
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="approved", note="tampered",
        )
    assert error.value.status_code == 422


def test_approval_rejects_unverified_mapping_evidence(db_session):
    document = document_with_mapping()
    document["mappings"][0]["evidence"]["status"] = "unverified"
    add_review(db_session, document=document)
    with pytest.raises(MhrMappingReviewDecisionError) as error:
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="approved", note="unverified",
        )
    assert error.value.status_code == 422


def test_decision_and_audit_event_can_be_rolled_back_together(db_session):
    add_review(db_session)
    decide_mapping_review(
        db_session, review_id="review-1", entity_id="life-1",
        reviewer_user_id="reviewer", decision="rejected", note="rollback test",
    )
    db_session.rollback()
    review = db_session.get(MhrMappingReviewRecord, "review-1")
    events = db_session.query(MhrMappingReviewEventRecord).filter_by(
        review_id="review-1"
    ).order_by(MhrMappingReviewEventRecord.event_sequence).all()
    assert review.decision == "pending"
    assert [event.event_type for event in events] == ["submitted"]


def test_decision_requires_a_nonempty_audit_reason(db_session):
    add_review(db_session)
    with pytest.raises(MhrMappingReviewDecisionError):
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="rejected", note="   ",
        )


def test_approval_rejects_source_model_digest_mismatch(db_session):
    document = document_with_mapping()
    document["source_model"]["sha256"] = "e" * 64
    add_review(db_session, document=document)
    with pytest.raises(MhrMappingReviewDecisionError) as error:
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="approved", note="source digest mismatch",
        )
    assert error.value.status_code == 422


def test_approval_rejects_legacy_review_without_asset_bindings(db_session):
    add_review(db_session)
    review = db_session.get(MhrMappingReviewRecord, "review-1")
    review.source_model_asset_id = None
    db_session.commit()
    with pytest.raises(MhrMappingReviewDecisionError) as error:
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="approved", note="legacy no assets",
        )
    assert error.value.status_code == 422


def test_approval_rejects_asset_file_tampering(db_session):
    add_review(db_session)
    review = db_session.get(MhrMappingReviewRecord, "review-1")
    asset = db_session.get(MhrTrustedAssetRecord, review.source_model_asset_id)
    path = db_session.info["mhr_trusted_asset_store"].root / asset.storage_key
    path.write_bytes(b"tampered")
    with pytest.raises(MhrMappingReviewDecisionError) as error:
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="approved", note="tampered asset",
        )
    assert error.value.status_code == 422


def test_approval_rejects_superseded_asset(db_session):
    add_review(db_session)
    register_trusted_asset(
        db_session, db_session.info["mhr_trusted_asset_store"],
        entity_id="life-1", uploader_user_id="owner",
        asset_kind="source_model", content=b"new-source-model",
    )
    with pytest.raises(MhrMappingReviewDecisionError) as error:
        decide_mapping_review(
            db_session, review_id="review-1", entity_id="life-1",
            reviewer_user_id="reviewer", decision="approved", note="superseded source",
        )
    assert error.value.status_code == 422
