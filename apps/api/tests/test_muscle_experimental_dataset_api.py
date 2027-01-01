from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)
BOOTSTRAP = "muscle-dataset-api-bootstrap-secret-32-bytes"
PASSWORD = "muscle-dataset-api-owner-password-long-enough"


def _create_owned_life(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "muscle-dataset-owner-" + uuid4().hex[:12]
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


def _payload(**overrides):
    value = {
        "source_title": "Open biomechanics dataset",
        "source_authors": ["Research Group A"],
        "source_doi": "10.1234/example.dataset",
        "source_url": "https://example.org/dataset",
        "source_version": "1.0",
        "published_at": "2026-12-01T00:00:00Z",
        "license_identifier": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "ethics_statement": "Ethics approval details recorded by source.",
        "consent_statement": "Source reports informed consent.",
        "dataset_scope": "Adult healthy participants; isometric knee extension.",
        "target_muscles": ["vastus_lateralis", "rectus_femoris"],
        "measurement_modalities": ["ultrasound", "surface_emg"],
        "source_manifest": {"files": [{"name": "trial.csv", "sha256": "a" * 64}]},
    }
    value.update(overrides)
    return value


def test_dataset_api_registers_and_lists_owner_scoped_records(monkeypatch):
    headers, entity_id = _create_owned_life(monkeypatch)
    url = f"/api/v1/life/{entity_id}/muscle-experimental-datasets"
    created = client.post(url, headers=headers, json=_payload())
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["status"] == "draft"
    assert record["license_review_status"] == "pending"
    assert record["privacy_review_status"] == "pending"
    assert len(record["manifest_sha256"]) == 64
    assert record["manifest_sha256"] != "a" * 64
    listing = client.get(url, headers=headers)
    assert listing.status_code == 200, listing.text
    assert [item["dataset_id"] for item in listing.json()] == [record["dataset_id"]]


def test_dataset_api_rejects_foreign_owner_and_requires_user_session(monkeypatch):
    owner_headers, entity_id = _create_owned_life(monkeypatch)
    username = "muscle-dataset-other-" + uuid4().hex[:12]
    client.post("/api/v1/auth/register", json={
        "bootstrap_token": BOOTSTRAP, "username": username, "password": PASSWORD,
    })
    login = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    foreign_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    url = f"/api/v1/life/{entity_id}/muscle-experimental-datasets"
    denied_create = client.post(url, headers=foreign_headers, json=_payload())
    denied_list = client.get(url, headers=foreign_headers)
    assert denied_create.status_code == 404
    assert denied_list.status_code == 404
    assert client.post(url, json=_payload()).status_code == 401
    assert client.get(url).status_code == 401


def test_dataset_api_rejects_invalid_source_and_timezone(monkeypatch):
    headers, entity_id = _create_owned_life(monkeypatch)
    url = f"/api/v1/life/{entity_id}/muscle-experimental-datasets"
    invalid_url = client.post(url, headers=headers, json=_payload(source_url="http://example.org/data"))
    invalid_time = client.post(url, headers=headers, json=_payload(published_at="2026-12-01T00:00:00"))
    assert invalid_url.status_code == 422
    assert invalid_time.status_code == 422
