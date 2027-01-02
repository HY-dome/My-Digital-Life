from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.muscle_experimental_dataset import register_experimental_dataset
from app.ai.muscle_experiment_protocols import (
    MuscleExperimentProtocolError,
    create_experiment_protocol,
    list_owned_experiment_protocols,
)
from app.database import Base
from app.models import LifeRecord, MuscleExperimentalDataFileRecord, MuscleExperimentalDatasetRecord, UserRecord


@pytest.fixture
def protocol_context():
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
        db.flush()
        dataset = register_experimental_dataset(
            db, entity_id="life-1", owner_user_id="owner-1",
            source_title="Biomechanics dataset", source_authors=["Research Group"],
            source_url="https://example.org/dataset", source_version="1",
            license_identifier="CC-BY-4.0", dataset_scope="Adult participants",
            target_muscles=["vastus_lateralis", "rectus_femoris"],
            measurement_modalities=["surface_emg"],
            source_manifest={"files": []},
            now=datetime(2027, 1, 2, tzinfo=timezone.utc),
        )
        db.commit()
        yield db, dataset.dataset_id
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _create(db, dataset_id, **overrides):
    values = {
        "entity_id": "life-1",
        "dataset_id": dataset_id,
        "owner_user_id": "owner-1",
        "pseudonymous_subject_code": "SUBJ-0007",
        "target_muscle": "vastus_lateralis",
        "task_type": "isometric_knee_extension",
        "measurement_kind": "direct_measurement",
        "device_name": "EMG Device A",
        "device_configuration": {"channels": 8, "gain": 1000},
        "sampling_rate_hz": 2000,
        "joint_angles": {"knee_flexion": 30.0},
        "units": {"emg": "mV", "knee_flexion": "degree"},
        "processing_steps": [{"step": "bandpass", "low_hz": 20, "high_hz": 450}],
        "missing_data": {"strategy": "none", "missing_samples": 0},
        "measurement_uncertainty": {"emg_standard_error_mV": 0.02},
        "now": datetime(2027, 1, 2, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return create_experiment_protocol(db, **values)


def test_protocol_registration_and_owner_scoped_listing(protocol_context):
    db, dataset_id = protocol_context
    record = _create(db, dataset_id)
    db.commit()
    assert record.status == "draft"
    assert record.created_by_user_id == "owner-1"
    assert record.target_muscle == "vastus_lateralis"
    rows = list_owned_experiment_protocols(
        db, entity_id="life-1", dataset_id=dataset_id, owner_user_id="owner-1",
    )
    assert [row.protocol_id for row in rows] == [record.protocol_id]
    with pytest.raises(MuscleExperimentProtocolError, match="不属于"):
        list_owned_experiment_protocols(
            db, entity_id="life-1", dataset_id=dataset_id, owner_user_id="other-1",
        )


@pytest.mark.parametrize("overrides, message", [
    ({"pseudonymous_subject_code": "person@example.org"}, "匿名研究代码"),
    ({"target_muscle": "biceps_brachii"}, "目标肌肉"),
    ({"sampling_rate_hz": float("nan")}, "有限数值"),
    ({"mvc_percent": 101}, "MVC"),
    ({"joint_angles": {"knee": float("inf")}}, "有限数值"),
    ({"external_load_value": 5}, "必须提供单位"),
    ({"processing_steps": [{"payload": "x" * (70 * 1024)}]}, "超过"),
])
def test_protocol_rejects_invalid_or_unbounded_measurement_metadata(protocol_context, overrides, message):
    db, dataset_id = protocol_context
    with pytest.raises(MuscleExperimentProtocolError, match=message):
        _create(db, dataset_id, **overrides)


def test_protocol_calibration_file_must_be_active_and_same_dataset(protocol_context):
    db, dataset_id = protocol_context
    with pytest.raises(MuscleExperimentProtocolError, match="校准文件"):
        _create(db, dataset_id, calibration_file_id="missing-file")


def test_restricted_dataset_cannot_expose_protocol_listing(protocol_context):
    db, dataset_id = protocol_context
    dataset = db.get(MuscleExperimentalDatasetRecord, dataset_id)
    dataset.status = "restricted"
    db.flush()
    with pytest.raises(MuscleExperimentProtocolError, match="当前状态不可读取"):
        list_owned_experiment_protocols(
            db, entity_id="life-1", dataset_id=dataset_id, owner_user_id="owner-1",
        )
