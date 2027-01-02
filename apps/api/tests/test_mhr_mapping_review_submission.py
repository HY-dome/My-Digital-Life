import hashlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_mapping_review_service import (
    MhrMappingReviewSubmissionError,
    submit_mapping_review,
)
from app.database import Base
from app.ai.mhr_trusted_assets import MhrTrustedAssetStore, register_trusted_asset
from app.models import MhrTrustedAssetRecord
from app.models import (
    LifeRecord,
    MhrMappingReviewEventRecord,
    MhrMappingReviewRecord,
    UserRecord,
)


@pytest.fixture
def db_session(tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    asset_store = MhrTrustedAssetStore(tmp_path / "trusted-assets")
    with factory() as session:
        session.add_all([
            UserRecord(
                user_id="owner-user",
                username="owner",
                password_hash="scrypt$fixture",
                is_active=True,
            ),
            UserRecord(
                user_id="other-user",
                username="other",
                password_hash="scrypt$fixture",
                is_active=True,
            ),
        ])
        session.flush()
        session.add(
            LifeRecord(entity_id="life-1", owner_user_id="owner-user")
        )
        session.commit()
        session.info["mhr_trusted_asset_store"] = asset_store
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _valid_document(source_sha256="a" * 64):
    import json

    joints = []
    for index in range(127):
        joints.append({
            "index": index,
            "name": f"joint-{index}",
            "parent_index": -1 if index == 0 else 0,
            "parent_name": None if index == 0 else "joint-0",
            "position": [0.0, 0.0, 0.0],
            "quaternion": [0.0, 0.0, 0.0, 1.0],
            "scale": [1.0, 1.0, 1.0],
        })
    document = {
        "schema_version": 1,
        "source_model": {
            "name": "MS-Human-700",
            "version": "fixture",
            "model_file": "model.xml",
            "commit": "a" * 40,
            "sha256": source_sha256,
        },
        "source_reference_pose": "first_exported_keyframe_requires_review",
        "target_rig": {"joint_count": 127, "joints": joints},
        "source_body_inventory": [
            {
                "bodyName": "world",
                "parentBodyName": None,
                "jointNames": [],
                "restLocalPositionM": [0.0, 0.0, 0.0],
                "restLocalQuaternion": [0.0, 0.0, 0.0, 1.0],
                "disposition": "pending_manual_review",
                "review_reason": "根节点",
            },
            {
                "bodyName": "torso",
                "parentBodyName": "world",
                "jointNames": ["torso_joint"],
                "restLocalPositionM": [0.0, 0.0, 0.0],
                "restLocalQuaternion": [0.0, 0.0, 0.0, 1.0],
                "disposition": "pending_manual_review",
                "review_reason": "待人工审核",
            },
        ],
        "mappings": [],
        "explicitly_unmapped_bodies": [
            {"sourceBodyName": "torso", "reason": "仅用于结构校验测试，尚未映射"}
        ],
    }
    return json.dumps(document, separators=(",", ":"))


def _trusted_assets(db_session):
    assets = {}
    for kind in ("source_model", "reference_pose", "target_rig", "metadata"):
        record = db_session.query(MhrTrustedAssetRecord).filter_by(entity_id="life-1", asset_kind=kind).order_by(MhrTrustedAssetRecord.revision.desc()).first()
        if record is None:
            record = register_trusted_asset(db_session, db_session.info["mhr_trusted_asset_store"], entity_id="life-1", uploader_user_id="owner-user", asset_kind=kind, content=(kind + "-fixture-content").encode())
        assets[kind] = record
    return assets

def _submit(db_session, **overrides):
    assets = _trusted_assets(db_session)
    document = _valid_document(assets["source_model"].sha256)
    document_value = __import__("json").loads(document)
    document_value["provenance"] = {
        "mujoco_trajectory_sha256": assets["reference_pose"].sha256,
        "mhr_rest_rig_sha256": assets["target_rig"].sha256,
        "mhr_export_report_sha256": assets["metadata"].sha256,
    }
    document = __import__("json").dumps(document_value, separators=(",", ":"))
    values = {
        "entity_id": "life-1", "submitter_user_id": "owner-user", "model_family": "MHR v1.2.2",
        "mapping_document_json": document, "mapping_document_sha256": hashlib.sha256(document.encode()).hexdigest(),
        "source_model_sha256": assets["source_model"].sha256,
        "source_reference_pose_sha256": assets["reference_pose"].sha256,
        "target_rig_sha256": assets["target_rig"].sha256, "metadata_revision": "mhr-runtime-metadata-v1",
        "source_model_asset_id": assets["source_model"].asset_id, "reference_pose_asset_id": assets["reference_pose"].asset_id,
        "target_rig_asset_id": assets["target_rig"].asset_id, "metadata_asset_id": assets["metadata"].asset_id,
    }
    values.update(overrides)
    return submit_mapping_review(db_session, **values)

def test_owner_can_submit_pending_mapping_review_with_first_event(db_session):
    review = _submit(db_session)
    db_session.commit()
    assert review.decision == "pending"
    assert review.document_revision == 1
    assert review.submitted_by == "owner-user"
    assert review.source_model_asset_id and review.reference_pose_asset_id
    assert review.target_rig_asset_id and review.metadata_asset_id
    events = db_session.query(MhrMappingReviewEventRecord).filter_by(
        review_id=review.review_id
    ).all()
    assert len(events) == 1
    assert events[0].event_sequence == 1
    assert events[0].event_type == "submitted"
    assert events[0].actor_user_id == "owner-user"


def test_non_owner_cannot_submit_mapping_review(db_session):
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, submitter_user_id="other-user")


def test_mapping_document_digest_is_recomputed_from_raw_json(db_session):
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, mapping_document_sha256="d" * 64)


def test_mapping_review_requires_valid_json_object(db_session):
    document = "[]"
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(
            db_session,
            mapping_document_json=document,
            mapping_document_sha256=hashlib.sha256(document.encode()).hexdigest(),
        )


def test_asset_digests_must_be_sha256(db_session):
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, source_model_sha256="not-a-digest")


def test_each_submission_creates_a_new_review_revision(db_session):
    first = _submit(db_session)
    db_session.commit()
    second = _submit(db_session)
    db_session.commit()
    assert first.document_revision == 1
    assert second.document_revision == 2
    assert first.review_id != second.review_id
    assert db_session.query(MhrMappingReviewRecord).count() == 2


def test_submission_rejects_wrong_asset_kind(db_session):
    assets = _trusted_assets(db_session)
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, source_model_asset_id=assets["metadata"].asset_id)


def test_submission_rejects_superseded_asset(db_session):
    assets = _trusted_assets(db_session)
    register_trusted_asset(
        db_session, db_session.info["mhr_trusted_asset_store"],
        entity_id="life-1", uploader_user_id="owner-user",
        asset_kind="source_model", content=b"source-model-replacement",
    )
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(db_session, source_model_asset_id=assets["source_model"].asset_id)


def test_submission_rejects_document_source_digest_mismatch(db_session):
    _trusted_assets(db_session)
    document = _valid_document("f" * 64)
    with pytest.raises(MhrMappingReviewSubmissionError):
        _submit(
            db_session, mapping_document_json=document,
            mapping_document_sha256=hashlib.sha256(document.encode()).hexdigest(),
        )
