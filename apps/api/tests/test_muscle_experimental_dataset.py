import hashlib
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.muscle_experimental_dataset import (
    MuscleExperimentalDatasetError,
    canonical_manifest_bytes,
    list_owned_experimental_datasets,
    register_experimental_dataset,
)
from app.database import Base
from app.models import LifeRecord, UserRecord


@pytest.fixture
def dataset_context():
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add_all([
            UserRecord(user_id="owner-1", username="owner-1", password_hash="x", is_active=True),
            UserRecord(user_id="other-1", username="other-1", password_hash="x", is_active=True),
        ])
        db.flush()
        db.add(LifeRecord(entity_id="life-1", owner_user_id="owner-1"))
        db.commit()
        yield db
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _register(db, **overrides):
    values = {
        "entity_id": "life-1",
        "owner_user_id": "owner-1",
        "source_title": "Open biomechanics dataset",
        "source_authors": ["Research Group A"],
        "source_url": "https://example.org/dataset",
        "source_version": "1.0",
        "license_identifier": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "dataset_scope": "Adult healthy participants; isometric knee extension.",
        "target_muscles": ["vastus_lateralis", "rectus_femoris"],
        "measurement_modalities": ["ultrasound", "surface_emg"],
        "source_manifest": {"files": [{"name": "trial.csv", "sha256": "a" * 64}]},
        "now": datetime(2027, 1, 2, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return register_experimental_dataset(db, **values)


def test_register_dataset_computes_server_digest_and_starts_pending(dataset_context):
    db = dataset_context
    record = _register(db)
    db.commit()
    assert record.status == "draft"
    assert record.license_review_status == "pending"
    assert record.privacy_review_status == "pending"
    canonical = canonical_manifest_bytes(record.source_manifest_json)
    assert record.manifest_sha256 == hashlib.sha256(canonical).hexdigest()
    assert record.manifest_sha256 != "a" * 64


def test_manifest_hash_is_stable_under_object_key_order(dataset_context):
    db = dataset_context
    first = _register(db, source_manifest={"b": 2, "a": 1})
    db.commit()
    second = _register(db, source_title="Second source", source_manifest={"a": 1, "b": 2})
    db.commit()
    assert first.source_manifest_json["source_manifest"] == second.source_manifest_json["source_manifest"]
    assert first.manifest_sha256 != second.manifest_sha256


def test_dataset_registration_rejects_foreign_owner_and_inactive_user(dataset_context):
    db = dataset_context
    with pytest.raises(MuscleExperimentalDatasetError, match="所有权"):
        _register(db, owner_user_id="other-1")
    db.get(UserRecord, "owner-1").is_active = False
    db.flush()
    with pytest.raises(MuscleExperimentalDatasetError, match="停用"):
        _register(db)


@pytest.mark.parametrize("url", [
    "http://example.org/dataset",
    "https://user:password@example.org/dataset",
    "javascript:alert(1)",
    "https:///missing-host",
])
def test_dataset_registration_rejects_unsafe_source_urls(dataset_context, url):
    with pytest.raises(MuscleExperimentalDatasetError, match="HTTPS"):
        _register(dataset_context, source_url=url)


def test_dataset_registration_rejects_nonfinite_or_oversized_manifest(dataset_context):
    with pytest.raises(MuscleExperimentalDatasetError, match="有限"):
        canonical_manifest_bytes({"not_finite": float("nan")})
    with pytest.raises(MuscleExperimentalDatasetError, match="1 MiB"):
        canonical_manifest_bytes({"payload": "x" * (1024 * 1024)})


def test_list_datasets_is_scoped_to_entity_owner(dataset_context):
    db = dataset_context
    _register(db)
    db.commit()
    rows = list_owned_experimental_datasets(db, entity_id="life-1", owner_user_id="owner-1")
    assert len(rows) == 1
    with pytest.raises(MuscleExperimentalDatasetError, match="不属于"):
        list_owned_experimental_datasets(db, entity_id="life-1", owner_user_id="other-1")
