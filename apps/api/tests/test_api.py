from io import BytesIO

from PIL import Image
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"})


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_life_starts_with_autonomy_disabled():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    assert response.json()["status"] == "IDLE"
    assert response.json()["autonomy_enabled"] is False


def test_stop_disables_autonomy():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "STOPPED"
    assert response.json()["autonomy_enabled"] is False


def test_unknown_action_is_rejected():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "FLY", "parameters": {}},
    )
    assert response.status_code == 422


def test_stopped_life_cannot_be_resumed_by_pause():
    life = client.post("/api/v1/life").json()
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "PAUSE", "parameters": {}},
    )
    assert response.status_code == 409


def test_reset_returns_stopped_life_to_idle_without_autonomy():
    life = client.post("/api/v1/life").json()
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(f"/api/v1/life/{life['entity_id']}/reset")
    assert response.status_code == 200
    assert response.json()["status"] == "IDLE"
    assert response.json()["autonomy_enabled"] is False


def test_pause_and_resume_life():
    life = client.post("/api/v1/life").json()
    paused = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "PAUSE", "parameters": {}},
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "PAUSED"

    resumed = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "IDLE"


def test_resume_is_rejected_unless_paused():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert response.status_code == 409


def test_stop_cannot_be_resumed_without_reset():
    life = client.post("/api/v1/life").json()
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert response.status_code == 409


def test_execution_events_sync_life_status_and_are_idempotent():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-001"
    started = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WALK", "request_id": request_id, "parameters": {}},
    )
    assert started.status_code == 200
    assert started.json()["execution_status"] == "queued"
    assert started.json()["status"] == "ACTING"

    running = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "running", "revision": 1},
    )
    assert running.status_code == 200
    assert running.json()["execution_status"] == "running"

    completed = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "completed", "revision": 2},
    )
    assert completed.status_code == 200
    assert completed.json()["execution_status"] == "completed"
    assert completed.json()["status"] == "IDLE"

    replay = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "completed", "revision": 2},
    )
    assert replay.status_code == 200
    assert replay.json()["execution_revision"] == 2


def test_execution_update_rejects_stale_request_and_revision_gap():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-002"
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WAVE", "request_id": request_id, "parameters": {}},
    )
    gap = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "completed", "revision": 2},
    )
    assert gap.status_code == 409

    stale = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/another-request",
        json={"status": "running", "revision": 1},
    )
    assert stale.status_code == 409


def test_stopped_life_remains_stopped_after_late_execution_event():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-003"
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WAVE", "request_id": request_id, "parameters": {}},
    )
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "cancelled", "revision": 1, "detail": "Emergency stop"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "STOPPED"


def test_reset_invalidates_previous_execution_events():
    life = client.post("/api/v1/life").json()
    request_id = "execution-test-reset"
    client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WALK", "request_id": request_id, "parameters": {}},
    )
    reset = client.post(f"/api/v1/life/{life['entity_id']}/reset")
    assert reset.status_code == 200
    assert reset.json()["execution_id"] is None
    assert reset.json()["execution_status"] == "idle"
    stale = client.post(
        f"/api/v1/life/{life['entity_id']}/executions/{request_id}",
        json={"status": "running", "revision": 1},
    )
    assert stale.status_code == 409


def test_new_action_is_rejected_while_execution_is_active():
    life = client.post("/api/v1/life").json()
    first = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WALK", "request_id": "active-run-1", "parameters": {}},
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v1/life/{life['entity_id']}/commands",
        json={"action": "WAVE", "request_id": "active-run-2", "parameters": {}},
    )
    assert second.status_code == 409



def make_test_png():
    image = BytesIO()
    Image.new("RGB", (4, 4), (10, 20, 30)).save(image, format="PNG")
    return image.getvalue()

def make_test_wav(duration_ms=100):
    import wave
    buffer = BytesIO()
    frame_count = 16_000 * duration_ms // 1000
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16_000)
        audio.writeframes(b"\x00\x00" * frame_count)
    return buffer.getvalue()



def test_consented_image_upload_is_ephemeral_and_uses_detected_mime():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/media",
        files={"file": ("capture.bin", make_test_png(), "application/octet-stream")},
        data={
            "source": "camera-front",
            "captured_at": "2026-12-26T12:00:00+00:00",
            "consent_granted": "true",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["modality"] == "image"
    assert payload["mime_type"] == "image/png"
    assert payload["retention"] == "ephemeral_memory_only"
    assert payload["uploaded_media_is_in_long_term_memory"] is False
    assert payload["media_ref"].startswith("media:")


def test_image_upload_requires_explicit_consent_and_timezone():
    life = client.post("/api/v1/life").json()
    common = {
        "source": "camera-front",
        "captured_at": "2026-12-26T12:00:00+00:00",
    }
    denied = client.post(
        f"/api/v1/life/{life['entity_id']}/media",
        files={"file": ("capture.png", make_test_png(), "image/png")},
        data={**common, "consent_granted": "false"},
    )
    assert denied.status_code == 403

    naive_time = client.post(
        f"/api/v1/life/{life['entity_id']}/media",
        files={"file": ("capture.png", make_test_png(), "image/png")},
        data={"source": "camera-front", "captured_at": "2026-12-26T12:00:00", "consent_granted": "true"},
    )
    assert naive_time.status_code == 422


def test_image_upload_rejects_oversized_request_before_multipart_parsing():
    life = client.post("/api/v1/life").json()
    response = client.post(
        f"/api/v1/life/{life['entity_id']}/media",
        files={"file": ("large.png", b"x" * (8 * 1024 * 1024 + 1), "image/png")},
        data={
            "source": "camera-front",
            "captured_at": "2026-12-26T12:00:00+00:00",
            "consent_granted": "true",
        },
    )
    assert response.status_code == 413



def test_temporary_image_can_be_deleted_before_expiry():
    life = client.post("/api/v1/life").json()
    uploaded = client.post(
        f"/api/v1/life/{life['entity_id']}/media",
        files={"file": ("capture.png", make_test_png(), "image/png")},
        data={
            "source": "camera-front",
            "captured_at": "2026-12-26T12:00:00+00:00",
            "consent_granted": "true",
        },
    )
    assert uploaded.status_code == 200
    media_ref = uploaded.json()["media_ref"]
    deleted = client.delete(
        f"/api/v1/life/{life['entity_id']}/media/{media_ref}"
    )
    assert deleted.status_code == 200
    assert deleted.json()["retained"] is False
    repeated = client.delete(
        f"/api/v1/life/{life['entity_id']}/media/{media_ref}"
    )
    assert repeated.status_code == 404



def test_uploaded_image_perception_persists_unverified_episodic_evidence(monkeypatch):
    import json
    from datetime import datetime
    from app.ai.contracts import ModelCapabilities, PerceptionResult
    from app.ai.router import ModelRouter

    class VisionFixture:
        name = "vision-fixture"
        capabilities = ModelCapabilities(modalities=frozenset({"text", "image"}))

        async def complete(self, request):
            raise AssertionError("vision route must not call text completion")

        async def perceive(self, perception_input, media_bytes, *, model):
            assert media_bytes == make_test_png()
            return PerceptionResult(
                media_ref=perception_input.media_ref,
                modality="image",
                source=perception_input.source,
                captured_at=perception_input.captured_at,
                provider=self.name,
                model=model,
                findings=[{
                    "kind": "observation",
                    "statement": "A small test image contains a visible table-like shape.",
                    "confidence": 0.82,
                    "uncertainty": "Synthetic fixture; shape classification is approximate.",
                    "evidence_status": "unverified_observation",
                }, {
                    "kind": "inference",
                    "statement": "The shape may be a table.",
                    "confidence": 0.61,
                    "uncertainty": "The image is a synthetic fixture.",
                    "evidence_status": "model_inference",
                }],
            )

    roles = {"perception": "vision-test-model"}
    monkeypatch.setenv("AI_AGENT_MODELS_JSON", json.dumps(roles))
    router = ModelRouter(
        providers={"vision": VisionFixture()},
        task_routes={"perception": "vision"},
    )
    monkeypatch.setattr("app.main.build_router_from_environment", lambda: router)

    life = client.post("/api/v1/life").json()
    uploaded = client.post(
        f"/api/v1/life/{life['entity_id']}/media",
        files={"file": ("capture.png", make_test_png(), "image/png")},
        data={
            "source": "camera-front",
            "captured_at": "2026-12-26T12:00:00+00:00",
            "consent_granted": "true",
        },
    )
    assert uploaded.status_code == 200
    media_ref = uploaded.json()["media_ref"]

    perceived = client.post(
        f"/api/v1/life/{life['entity_id']}/media/{media_ref}/perceive"
    )
    assert perceived.status_code == 200
    result = perceived.json()
    assert result["provider"] == "vision-fixture"
    assert result["model"] == "vision-test-model"
    assert len(result["memory_ids"]) == 2
    assert result["raw_media_persisted"] is False
    assert result["all_findings_are_verified_facts"] is False

    memories = client.get(
        f"/api/v1/life/{life['entity_id']}/memories",
        params={"memory_type": "episodic", "limit": 20},
    )
    assert memories.status_code == 200
    perception_memories = [
        item for item in memories.json()
        if item["source"] == "perception:vision-fixture"
    ]
    assert len(perception_memories) == 2
    assert {item["context"]["evidence_status"] for item in perception_memories} == {
        "unverified_observation", "model_inference"
    }
    assert all(item["context"]["raw_media_persisted"] is False for item in perception_memories)

    repeated = client.post(
        f"/api/v1/life/{life['entity_id']}/media/{media_ref}/perceive"
    )
    assert repeated.status_code == 404


def test_audio_upload_validates_pcm_wav_and_stores_only_temporarily():
    life = client.post("/api/v1/life").json()
    wav = make_test_wav(250)
    uploaded = client.post(
        f"/api/v1/life/{life['entity_id']}/media/audio",
        files={"file": ("capture.wav", wav, "audio/wav")},
        data={"source": "microphone", "captured_at": "2026-12-26T12:00:00+00:00", "consent_granted": "true"},
    )
    assert uploaded.status_code == 200
    payload = uploaded.json()
    assert payload["modality"] == "audio"
    assert payload["mime_type"] == "audio/wav"
    assert payload["duration_ms"] == 250
    assert payload["retention"] == "ephemeral_memory_only"


def test_audio_upload_rejects_malformed_wav_even_when_client_claims_audio_mime():
    life = client.post("/api/v1/life").json()
    uploaded = client.post(
        f"/api/v1/life/{life['entity_id']}/media/audio",
        files={"file": ("capture.wav", b"not a wav file", "audio/wav")},
        data={"source": "microphone", "captured_at": "2026-12-26T12:00:00+00:00", "consent_granted": "true"},
    )
    assert uploaded.status_code == 422


def test_uploaded_audio_perception_stores_unverified_transcript_evidence(monkeypatch):
    import json
    from app.ai.contracts import ModelCapabilities, PerceptionResult
    from app.ai.router import ModelRouter

    class AudioFixture:
        name = "audio-fixture"
        capabilities = ModelCapabilities(modalities=frozenset({"text", "audio"}))
        async def complete(self, request):
            raise AssertionError("audio route must not call text completion")
        async def perceive(self, perception_input, media_bytes, *, model):
            assert perception_input.modality == "audio"
            assert perception_input.duration_ms == 250
            assert media_bytes == make_test_wav(250)
            return PerceptionResult(
                media_ref=perception_input.media_ref,
                modality="audio",
                source=perception_input.source,
                captured_at=perception_input.captured_at,
                provider=self.name,
                model=model,
                findings=[{"kind":"observation","statement":"A short spoken phrase was detected.","confidence":0.8,"uncertainty":"Synthetic test audio; transcription is unverified.","evidence_status":"unverified_observation"}],
            )

    monkeypatch.setenv("AI_AGENT_MODELS_JSON", json.dumps({"perception":"audio-test-model"}))
    monkeypatch.setattr("app.main.build_router_from_environment", lambda: ModelRouter(providers={"audio": AudioFixture()}, task_routes={"perception":"audio"}))
    life = client.post("/api/v1/life").json()
    uploaded = client.post(
        f"/api/v1/life/{life['entity_id']}/media/audio",
        files={"file": ("capture.wav", make_test_wav(250), "audio/wav")},
        data={"source":"microphone","captured_at":"2026-12-26T12:00:00+00:00","consent_granted":"true"},
    )
    assert uploaded.status_code == 200
    media_ref = uploaded.json()["media_ref"]
    perceived = client.post(f"/api/v1/life/{life['entity_id']}/media/{media_ref}/perceive")
    assert perceived.status_code == 200
    assert perceived.json()["findings"][0]["evidence_status"] == "unverified_observation"
    assert perceived.json()["raw_media_persisted"] is False
    repeated = client.post(f"/api/v1/life/{life['entity_id']}/media/{media_ref}/perceive")
    assert repeated.status_code == 404


def test_audio_upload_rejects_actual_duration_over_ten_seconds():
    life = client.post("/api/v1/life").json()
    uploaded = client.post(
        f"/api/v1/life/{life['entity_id']}/media/audio",
        files={"file": ("too-long.wav", make_test_wav(10_001), "audio/wav")},
        data={"source":"microphone","captured_at":"2026-12-26T12:00:00+00:00","consent_granted":"true"},
    )
    assert uploaded.status_code == 422

def test_analysis_artifact_download_is_private_and_nosniff(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    import hashlib

    import app.main as main_module

    content = b'{"metrics":"synthetic"}'
    digest = hashlib.sha256(content).hexdigest()
    record = SimpleNamespace(
        artifact_id="artifact-test-001",
        sha256=digest,
        byte_length=len(content),
        media_type="application/json",
    )
    monkeypatch.setattr(
        main_module, "current_user_id",
        SimpleNamespace(get=lambda: "owner-test"),
    )
    monkeypatch.setattr(main_module, "SessionLocal", lambda: nullcontext(object()))
    monkeypatch.setattr(
        main_module, "read_owned_analysis_run_artifact",
        lambda db, store, *, artifact_id, owner_user_id: (record, content),
    )

    monkeypatch.setattr(main_module, "_muscle_experimental_data_file_store", lambda: object())
    response = main_module.read_muscle_parameter_analysis_run_artifact_api("artifact-test-001")
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == "application/json"
    assert response.headers["x-content-sha256"] == digest
    assert response.headers["x-content-length"] == str(len(content))
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store, max-age=0"
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_analysis_artifact_download_requires_owner_session(monkeypatch):
    from types import SimpleNamespace
    import app.main as main_module

    monkeypatch.setattr(
        main_module, "current_user_id",
        SimpleNamespace(get=lambda: None),
    )
    import pytest
    with pytest.raises(main_module.HTTPException) as error:
        main_module.read_muscle_parameter_analysis_run_artifact_api("artifact-test-001")
    assert error.value.status_code == 401

def test_analysis_worker_upload_uses_hmac_identity_without_bearer(monkeypatch):
    import base64
    import json
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self):
            self.committed = False
            self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True
        def refresh(self, record): return None

    fake_db = FakeSession()
    artifact = SimpleNamespace(
        artifact_id="artifact-worker-001", run_id="run-worker-001",
        artifact_role="metrics_json", sha256="a" * 64, byte_length=7,
    )
    credential = SimpleNamespace(worker_id="analysis-worker-a", key_id="key-v1", credential_id="credential-worker-a")
    observed = {}
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    monkeypatch.setattr(main_module, "parse_analysis_worker_keyring", lambda raw: {("analysis-worker-a", "key-v1"): b"x" * 32})
    def fake_authenticate(db, **kwargs):
        observed["auth"] = kwargs
        return credential
    monkeypatch.setattr(main_module, "authenticate_analysis_worker_request", fake_authenticate)
    monkeypatch.setattr(main_module, "validate_analysis_worker_lease", lambda *args, **kwargs: SimpleNamespace(lease_id="lease-1"))
    monkeypatch.setattr(main_module, "register_analysis_run_artifact", lambda db, store, **kwargs: (observed.setdefault("artifact", kwargs), artifact)[1])
    monkeypatch.setattr(main_module, "_muscle_experimental_data_file_store", lambda: object())
    monkeypatch.setenv("ANALYSIS_WORKER_HMAC_KEYRING_JSON", '[{"worker_id":"analysis-worker-a","key_id":"key-v1","secret_base64":"eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg="}]')
    body = {
        "artifact_role": "metrics_json",
        "content_base64": base64.b64encode(b'{"ok":1}').decode(),
        "schema_version": "metrics-v1",
        "lease_token": "L" * 48,
    }
    response = TestClient(main_module.app).post(
        "/api/v1/muscle-analysis-worker/runs/run-worker-001/artifacts",
        json=body,
        headers={
            "X-Analysis-Worker-ID": "analysis-worker-a",
            "X-Analysis-Worker-Key-ID": "key-v1",
            "X-Analysis-Worker-Timestamp": "1798891200",
            "X-Analysis-Worker-Nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
            "X-Analysis-Worker-Signature": "A" * 43,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["worker_id"] == "analysis-worker-a"
    assert fake_db.committed is True
    assert observed["auth"]["method"] == "POST"
    assert observed["auth"]["canonical_path"].endswith("/run-worker-001/artifacts")
    assert observed["auth"]["body"]
    assert observed["artifact"]["actor_id"] == "analysis-worker-a"


def test_analysis_worker_upload_rolls_back_when_artifact_registration_fails(monkeypatch):
    import base64
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self): self.committed = False; self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True
    fake_db = FakeSession()
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    monkeypatch.setattr(main_module, "parse_analysis_worker_keyring", lambda raw: {("analysis-worker-a", "key-v1"): b"x" * 32})
    monkeypatch.setattr(main_module, "authenticate_analysis_worker_request", lambda *args, **kwargs: SimpleNamespace(worker_id="analysis-worker-a", key_id="key-v1", credential_id="credential-worker-a"))
    monkeypatch.setattr(main_module, "validate_analysis_worker_lease", lambda *args, **kwargs: SimpleNamespace(lease_id="lease-1"))
    monkeypatch.setattr(main_module, "register_analysis_run_artifact", lambda *args, **kwargs: (_ for _ in ()).throw(main_module.AnalysisRunArtifactError("synthetic registration failure")))
    monkeypatch.setattr(main_module, "_muscle_experimental_data_file_store", lambda: object())
    monkeypatch.setenv("ANALYSIS_WORKER_HMAC_KEYRING_JSON", '[{"worker_id":"analysis-worker-a","key_id":"key-v1","secret_base64":"eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHg="}]')
    response = TestClient(main_module.app).post(
        "/api/v1/muscle-analysis-worker/runs/run-worker-001/artifacts",
        json={"artifact_role":"metrics_json","content_base64":base64.b64encode(b'{"ok":1}').decode(),"schema_version":"metrics-v1","lease_token":"L"*48},
        headers={
            "X-Analysis-Worker-ID":"analysis-worker-a","X-Analysis-Worker-Key-ID":"key-v1",
            "X-Analysis-Worker-Timestamp":"1798891200","X-Analysis-Worker-Nonce":"MDEyMzQ1Njc4OWFiY2RlZg",
            "X-Analysis-Worker-Signature":"A"*43,
        },
    )
    assert response.status_code == 409
    assert fake_db.rolled_back is True
    assert fake_db.committed is False


def test_analysis_worker_upload_rejects_missing_hmac_headers_without_bearer():
    from fastapi.testclient import TestClient
    import app.main as main_module

    response = TestClient(main_module.app).post(
        "/api/v1/muscle-analysis-worker/runs/run-worker-001/artifacts",
        json={"artifact_role":"metrics_json","content_base64":"e30=","schema_version":"metrics-v1"},
    )
    assert response.status_code == 401




def test_analysis_worker_claim_route_commits_authenticated_lease(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self):
            self.committed = False
            self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True

    fake_db = FakeSession()
    observed = {}
    credential = SimpleNamespace(worker_id="analysis-worker-a", key_id="key-v1")
    expires_at = datetime(2027, 1, 2, 12, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    monkeypatch.setattr(main_module, "parse_analysis_worker_keyring", lambda raw: {("analysis-worker-a", "key-v1"): b"x" * 32})
    def fake_authenticate(db, **kwargs):
        observed["auth"] = kwargs
        return credential
    def fake_claim(db, **kwargs):
        observed["claim"] = kwargs
        return {
            "run_id": "run-claim-001", "lease_id": "lease-claim-001",
            "lease_token": "T" * 48, "expires_at": expires_at,
            "attempt_count": 1,
        }
    monkeypatch.setattr(main_module, "authenticate_analysis_worker_request", fake_authenticate)
    monkeypatch.setattr(main_module, "claim_analysis_worker_task", fake_claim)
    response = TestClient(main_module.app).post(
        "/api/v1/muscle-analysis-worker/tasks/claim",
        json={"lease_duration_seconds": 120},
        headers={
            "X-Analysis-Worker-ID": "analysis-worker-a",
            "X-Analysis-Worker-Key-ID": "key-v1",
            "X-Analysis-Worker-Timestamp": "1798891200",
            "X-Analysis-Worker-Nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
            "X-Analysis-Worker-Signature": "A" * 43,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["run_id"] == "run-claim-001"
    assert response.json()["lease_token"] == "T" * 48
    assert fake_db.committed is True
    assert fake_db.rolled_back is False
    assert observed["auth"]["required_scope"] == "analysis_task:claim"
    assert observed["claim"] == {
        "worker_id": "analysis-worker-a", "key_id": "key-v1",
        "lease_duration_seconds": 120,
    }


def test_analysis_worker_heartbeat_route_validates_and_renews_lease(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.main as main_module

    class FakeSession:
        def __init__(self):
            self.committed = False
            self.rolled_back = False
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def commit(self): self.committed = True
        def rollback(self): self.rolled_back = True

    fake_db = FakeSession()
    observed = {}
    credential = SimpleNamespace(
        worker_id="analysis-worker-a", key_id="key-v1",
        credential_id="credential-worker-a",
    )
    renewed = SimpleNamespace(
        lease_id="lease-heartbeat-001",
        expires_at=datetime(2027, 1, 2, 12, 5, tzinfo=timezone.utc),
    )
    monkeypatch.setattr(main_module, "SessionLocal", lambda: fake_db)
    monkeypatch.setattr(main_module, "parse_analysis_worker_keyring", lambda raw: {("analysis-worker-a", "key-v1"): b"x" * 32})
    def fake_authenticate(db, **kwargs):
        observed["auth"] = kwargs
        return credential
    def fake_validate(db, **kwargs):
        observed["validate"] = kwargs
        return SimpleNamespace(lease_id="lease-heartbeat-001")
    def fake_heartbeat(db, **kwargs):
        observed["heartbeat"] = kwargs
        return renewed
    monkeypatch.setattr(main_module, "authenticate_analysis_worker_request", fake_authenticate)
    monkeypatch.setattr(main_module, "validate_analysis_worker_lease", fake_validate)
    monkeypatch.setattr(main_module, "heartbeat_analysis_worker_lease", fake_heartbeat)
    response = TestClient(main_module.app).post(
        "/api/v1/muscle-analysis-worker/runs/run-heartbeat-001/heartbeat",
        json={"lease_token": "T" * 48, "lease_duration_seconds": 180},
        headers={
            "X-Analysis-Worker-ID": "analysis-worker-a",
            "X-Analysis-Worker-Key-ID": "key-v1",
            "X-Analysis-Worker-Timestamp": "1798891200",
            "X-Analysis-Worker-Nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
            "X-Analysis-Worker-Signature": "A" * 43,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["lease_id"] == "lease-heartbeat-001"
    assert fake_db.committed is True
    assert fake_db.rolled_back is False
    assert observed["auth"]["required_scope"] == "analysis_task:claim"
    assert observed["validate"]["credential_id"] == "credential-worker-a"
    assert observed["heartbeat"]["lease_token"] == "T" * 48
    assert observed["heartbeat"]["lease_duration_seconds"] == 180
