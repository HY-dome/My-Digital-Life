import hashlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.muscle_experimental_dataset import register_experimental_dataset
from app.ai.muscle_experimental_data_files import (
    MuscleExperimentalDataFileError,
    MuscleExperimentalDataFileStore,
    list_experimental_data_files,
    read_active_experimental_data_file,
    register_experimental_data_file,
)
from app.database import Base
from app.models import LifeRecord, MuscleExperimentalDatasetRecord, UserRecord


@pytest.fixture
def file_context(tmp_path):
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add(UserRecord(user_id="owner-1", username="owner-1", password_hash="x", is_active=True))
        db.flush()
        db.add(LifeRecord(entity_id="life-1", owner_user_id="owner-1"))
        db.flush()
        dataset = register_experimental_dataset(
            db, entity_id="life-1", owner_user_id="owner-1",
            source_title="Dataset", source_authors=["Research Group"],
            source_url="https://example.org/data", source_version="1",
            license_identifier="CC-BY-4.0", dataset_scope="Adult participants",
            target_muscles=["vastus_lateralis"], measurement_modalities=["surface_emg"],
            source_manifest={"files": []},
            now=datetime(2027, 1, 2, tzinfo=timezone.utc),
        )
        db.commit()
        yield db, dataset.dataset_id, MuscleExperimentalDataFileStore(tmp_path / "objects")
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_store_is_content_addressed_and_readback_is_verified(file_context):
    db, dataset_id, store = file_context
    content = b"muscle-measurement-data"
    record = register_experimental_data_file(
        db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
        original_filename="trial.csv", file_role="raw_measurement",
        content=content, media_type="text/csv",
    )
    db.commit()
    db.get(MuscleExperimentalDatasetRecord, dataset_id).status = "source_reviewed"
    db.commit()
    assert record.sha256 == hashlib.sha256(content).hexdigest()
    assert record.byte_length == len(content)
    assert record.storage_key == f"{record.sha256[:2]}/{record.sha256[2:]}"
    loaded, actual = read_active_experimental_data_file(
        db, store, dataset_id=dataset_id, file_id=record.file_id, owner_user_id="owner-1",
    )
    assert loaded.file_id == record.file_id and actual == content


def test_store_rejects_unsafe_names_roles_and_oversized_metadata(file_context):
    db, dataset_id, store = file_context
    with pytest.raises(MuscleExperimentalDataFileError, match="文件名"):
        register_experimental_data_file(
            db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
            original_filename="../../secret.csv", file_role="raw_measurement", content=b"x",
        )
    with pytest.raises(MuscleExperimentalDataFileError, match="角色"):
        register_experimental_data_file(
            db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
            original_filename="x.bin", file_role="executable", content=b"x",
        )
    with pytest.raises(MuscleExperimentalDataFileError, match="64 KiB"):
        register_experimental_data_file(
            db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
            original_filename="x.bin", file_role="metadata", content=b"x",
            processing_parameters={"large": "x" * (64 * 1024)},
        )


def test_derived_file_requires_same_dataset_source_and_commit(file_context):
    db, dataset_id, store = file_context
    source = register_experimental_data_file(
        db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
        original_filename="raw.csv", file_role="raw_measurement", content=b"raw",
    )
    db.flush()
    with pytest.raises(MuscleExperimentalDataFileError, match="提交摘要"):
        register_experimental_data_file(
            db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
            original_filename="processed.csv", file_role="processed_derivative",
            content=b"processed", derived_from_file_id=source.file_id,
        )
    derived = register_experimental_data_file(
        db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
        original_filename="processed.csv", file_role="processed_derivative",
        content=b"processed", derived_from_file_id=source.file_id,
        processing_code_commit="a" * 40,
    )
    assert derived.derived_from_file_id == source.file_id


def test_file_access_is_scoped_and_tampering_is_detected(file_context, tmp_path):
    db, dataset_id, store = file_context
    record = register_experimental_data_file(
        db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
        original_filename="raw.csv", file_role="raw_measurement", content=b"raw-bytes",
    )
    db.commit()
    with pytest.raises(MuscleExperimentalDataFileError, match="不属于"):
        list_experimental_data_files(db, dataset_id=dataset_id, owner_user_id="other-user")
    path = store.root / record.storage_key
    path.write_bytes(b"tampered")
    with pytest.raises(MuscleExperimentalDataFileError, match="校验失败"):
        read_active_experimental_data_file(
            db, store, dataset_id=dataset_id, file_id=record.file_id, owner_user_id="owner-1",
        )


def test_upload_is_locked_after_dataset_leaves_draft(file_context):
    db, dataset_id, store = file_context
    dataset = db.get(MuscleExperimentalDatasetRecord, dataset_id)
    dataset.status = "source_reviewed"
    db.flush()
    with pytest.raises(MuscleExperimentalDataFileError, match="draft"):
        register_experimental_data_file(
            db, store, dataset_id=dataset_id, uploader_user_id="owner-1",
            original_filename="raw.csv", file_role="raw_measurement", content=b"raw",
        )
