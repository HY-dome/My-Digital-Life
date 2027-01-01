import hashlib
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.models import MuscleExperimentalDataAccessEventRecord

from app.main import app

client = TestClient(app)
BOOTSTRAP = "muscle-file-api-bootstrap-secret-32-bytes"
PASSWORD = "muscle-file-api-owner-password-long-enough"


def _create_owned_life(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "muscle-file-owner-" + uuid4().hex[:12]
    registered = client.post("/api/v1/auth/register", json={
        "bootstrap_token": BOOTSTRAP, "username": username, "password": PASSWORD,
    })
    assert registered.status_code == 200, registered.text
    login = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    life = client.post("/api/v1/life", headers=headers)
    assert life.status_code == 200, life.text
    return headers, life.json()["entity_id"]


def _create_dataset(headers, entity_id):
    response = client.post(
        f"/api/v1/life/{entity_id}/muscle-experimental-datasets",
        headers=headers,
        json={
            "source_title": "Open biomechanics dataset",
            "source_authors": ["Research Group A"],
            "source_url": "https://example.org/dataset",
            "source_version": "1.0",
            "license_identifier": "CC-BY-4.0",
            "dataset_scope": "Adult participants; isometric knee extension.",
            "target_muscles": ["vastus_lateralis"],
            "measurement_modalities": ["surface_emg"],
            "source_manifest": {"files": []},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["dataset_id"]


def test_file_api_upload_list_and_verified_download(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSCLE_EXPERIMENTAL_DATA_ROOT", str(tmp_path / "objects"))
    headers, entity_id = _create_owned_life(monkeypatch)
    dataset_id = _create_dataset(headers, entity_id)
    base = f"/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files"
    content = b"surface-emg-sample,0.1,0.2"
    uploaded = client.post(
        base, headers=headers, data={"file_role": "raw_measurement"},
        files={"file": ("trial.csv", content, "text/csv")},
    )
    assert uploaded.status_code == 201, uploaded.text
    record = uploaded.json()
    assert record["sha256"] == hashlib.sha256(content).hexdigest()
    assert record["byte_length"] == len(content)
    listing = client.get(base, headers=headers)
    assert listing.status_code == 200
    assert [item["file_id"] for item in listing.json()] == [record["file_id"]]
    downloaded = client.get(f"{base}/{record['file_id']}/content", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content == content
    assert downloaded.headers["etag"] == f'"{record["sha256"]}"'
    assert downloaded.headers["content-type"] == "application/octet-stream"
    with SessionLocal() as db:
        events = list(db.scalars(
            select(MuscleExperimentalDataAccessEventRecord)
            .where(MuscleExperimentalDataAccessEventRecord.dataset_id == dataset_id)
            .order_by(MuscleExperimentalDataAccessEventRecord.created_at)
        ).all())
        assert [event.action for event in events] == [
            "file_uploaded", "file_listed", "file_downloaded",
        ]
        assert events[0].file_id == record["file_id"]
        assert events[2].file_sha256 == record["sha256"]
        assert events[2].byte_length == len(content)
        assert events[1].details_json == {"result_count": 1}


def test_file_api_enforces_owner_and_filename_boundaries(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSCLE_EXPERIMENTAL_DATA_ROOT", str(tmp_path / "objects"))
    owner_headers, entity_id = _create_owned_life(monkeypatch)
    dataset_id = _create_dataset(owner_headers, entity_id)
    username = "muscle-file-other-" + uuid4().hex[:12]
    client.post("/api/v1/auth/register", json={
        "bootstrap_token": BOOTSTRAP, "username": username, "password": PASSWORD,
    })
    login = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    foreign_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    base = f"/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files"
    denied = client.post(
        base, headers=foreign_headers, data={"file_role": "metadata"},
        files={"file": ("meta.json", b"{}", "application/json")},
    )
    assert denied.status_code == 404
    traversal = client.post(
        base, headers=owner_headers, data={"file_role": "metadata"},
        files={"file": ("../secret.csv", b"{}", "application/json")},
    )
    assert traversal.status_code == 422


def test_processed_derivative_requires_parent_and_code_commit(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSCLE_EXPERIMENTAL_DATA_ROOT", str(tmp_path / "objects"))
    headers, entity_id = _create_owned_life(monkeypatch)
    dataset_id = _create_dataset(headers, entity_id)
    base = f"/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files"
    source = client.post(
        base, headers=headers, data={"file_role": "raw_measurement"},
        files={"file": ("raw.csv", b"raw", "text/csv")},
    )
    assert source.status_code == 201, source.text
    missing_commit = client.post(
        base, headers=headers,
        data={"file_role": "processed_derivative", "derived_from_file_id": source.json()["file_id"]},
        files={"file": ("processed.csv", b"processed", "text/csv")},
    )
    assert missing_commit.status_code == 422
    derived = client.post(
        base, headers=headers,
        data={
            "file_role": "processed_derivative",
            "derived_from_file_id": source.json()["file_id"],
            "processing_code_commit": "a" * 40,
            "processing_parameters_json": '{"filter":"low-pass"}',
        },
        files={"file": ("processed.csv", b"processed", "text/csv")},
    )
    assert derived.status_code == 201, derived.text
    assert derived.json()["derived_from_file_id"] == source.json()["file_id"]


def test_file_api_rejects_empty_and_oversized_processing_metadata(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSCLE_EXPERIMENTAL_DATA_ROOT", str(tmp_path / "objects"))
    headers, entity_id = _create_owned_life(monkeypatch)
    dataset_id = _create_dataset(headers, entity_id)
    base = f"/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files"
    empty = client.post(
        base, headers=headers, data={"file_role": "metadata"},
        files={"file": ("empty.json", b"", "application/json")},
    )
    assert empty.status_code == 422
    oversized = client.post(
        base, headers=headers,
        data={"file_role": "metadata", "processing_parameters_json": '{"x":"' + ("a" * 65536) + '"}'},
        files={"file": ("meta.json", b"{}", "application/json")},
    )
    assert oversized.status_code == 413


def test_protocol_api_registers_owner_scoped_experiment_metadata(monkeypatch):
    headers, entity_id = _create_owned_life(monkeypatch)
    dataset_id = _create_dataset(headers, entity_id)
    base = f"/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/protocols"
    payload = {
        "pseudonymous_subject_code": "SUBJ-001",
        "target_muscle": "vastus_lateralis",
        "task_type": "isometric_knee_extension",
        "measurement_kind": "direct_measurement",
        "device_name": "EMG Device A",
        "device_configuration": {"channels": 8},
        "sampling_rate_hz": 2000,
        "joint_angles": {"knee_flexion": 30.0},
        "units": {"emg": "mV", "knee_flexion": "degree"},
        "processing_steps": [{"step": "bandpass", "low_hz": 20, "high_hz": 450}],
        "missing_data": {"strategy": "none"},
        "measurement_uncertainty": {"emg_standard_error_mV": 0.02},
    }
    created = client.post(base, headers=headers, json=payload)
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["status"] == "draft"
    assert record["pseudonymous_subject_code"] == "SUBJ-001"
    listing = client.get(base, headers=headers)
    assert listing.status_code == 200
    assert [item["protocol_id"] for item in listing.json()] == [record["protocol_id"]]

    invalid = dict(payload, target_muscle="biceps_brachii")
    rejected = client.post(base, headers=headers, json=invalid)
    assert rejected.status_code == 422
