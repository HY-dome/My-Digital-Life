import hashlib
from uuid import uuid4
from fastapi.testclient import TestClient
from app.database import SessionLocal
from app.main import app
from app.models import MhrTrustedAssetRecord

client = TestClient(app)
BOOTSTRAP = "trusted-asset-api-bootstrap-secret-32-bytes"
PASSWORD = "trusted-asset-api-owner-password-long-enough"

def _create_owned_life(monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", BOOTSTRAP)
    username = "trusted-asset-owner-" + uuid4().hex[:12]
    registered = client.post("/api/v1/auth/register", json={"bootstrap_token": BOOTSTRAP, "username": username, "password": PASSWORD})
    assert registered.status_code == 200, registered.text
    login = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    life = client.post("/api/v1/life", headers=headers)
    assert life.status_code == 200, life.text
    return headers, life.json()["entity_id"]

def test_trusted_asset_upload_list_and_verified_download(monkeypatch, tmp_path):
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(tmp_path / "assets"))
    headers, entity_id = _create_owned_life(monkeypatch)
    payload = b"trusted-asset-upload-content"
    uploaded = client.post(f"/api/v1/life/{entity_id}/mhr/trusted-assets", headers=headers, data={"asset_kind":"source_model"}, files={"file":("model.bin",payload,"application/octet-stream")})
    assert uploaded.status_code == 201, uploaded.text
    asset = uploaded.json()
    assert asset["sha256"] == hashlib.sha256(payload).hexdigest()
    assert asset["byte_size"] == len(payload) and asset["revision"] == 1
    listing = client.get(f"/api/v1/life/{entity_id}/mhr/trusted-assets", headers=headers)
    assert listing.status_code == 200 and [x["asset_id"] for x in listing.json()] == [asset["asset_id"]]
    downloaded = client.get(f"/api/v1/life/{entity_id}/mhr/trusted-assets/{asset['asset_id']}/content", headers=headers)
    assert downloaded.status_code == 200 and downloaded.content == payload
    assert downloaded.headers["etag"] == f'"{asset["sha256"]}"'
    assert downloaded.headers["content-type"] == "application/octet-stream"

def test_trusted_asset_upload_rejects_invalid_kind_and_empty_file(monkeypatch, tmp_path):
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(tmp_path / "assets"))
    headers, entity_id = _create_owned_life(monkeypatch)
    invalid = client.post(f"/api/v1/life/{entity_id}/mhr/trusted-assets", headers=headers, data={"asset_kind":"executable"}, files={"file":("bad.bin",b"payload","application/octet-stream")})
    assert invalid.status_code == 422
    empty = client.post(f"/api/v1/life/{entity_id}/mhr/trusted-assets", headers=headers, data={"asset_kind":"metadata"}, files={"file":("empty.bin",b"","application/octet-stream")})
    assert empty.status_code == 422

def test_trusted_asset_upload_and_download_require_life_owner(monkeypatch, tmp_path):
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(tmp_path / "assets"))
    owner_headers, entity_id = _create_owned_life(monkeypatch)
    username = "trusted-asset-other-" + uuid4().hex[:12]
    client.post("/api/v1/auth/register", json={"bootstrap_token":BOOTSTRAP,"username":username,"password":PASSWORD})
    login = client.post("/api/v1/auth/login", json={"username":username,"password":PASSWORD})
    foreign_headers = {"Authorization":f"Bearer {login.json()['access_token']}"}
    denied = client.post(f"/api/v1/life/{entity_id}/mhr/trusted-assets",headers=foreign_headers,data={"asset_kind":"metadata"},files={"file":("meta.json",b"{}","application/json")})
    assert denied.status_code == 404
    created = client.post(f"/api/v1/life/{entity_id}/mhr/trusted-assets",headers=owner_headers,data={"asset_kind":"metadata"},files={"file":("meta.json",b"{}","application/json")})
    assert created.status_code == 201
    denied_download = client.get(f"/api/v1/life/{entity_id}/mhr/trusted-assets/{created.json()['asset_id']}/content",headers=foreign_headers)
    assert denied_download.status_code == 404

def test_replacing_asset_version_hides_old_content_from_active_download(monkeypatch, tmp_path):
    monkeypatch.setenv("MHR_TRUSTED_ASSET_ROOT", str(tmp_path / "assets"))
    headers, entity_id = _create_owned_life(monkeypatch)
    url = f"/api/v1/life/{entity_id}/mhr/trusted-assets"
    first = client.post(url,headers=headers,data={"asset_kind":"target_rig"},files={"file":("rig.bin",b"rig-v1","application/octet-stream")})
    assert first.status_code == 201, first.text
    second = client.post(url,headers=headers,data={"asset_kind":"target_rig"},files={"file":("rig.bin",b"rig-v2","application/octet-stream")})
    assert second.status_code == 201, second.text
    with SessionLocal() as db:
        old = db.get(MhrTrustedAssetRecord, first.json()["asset_id"])
        assert old.status == "superseded"
    old_download = client.get(f"{url}/{first.json()['asset_id']}/content",headers=headers)
    assert old_download.status_code == 409
