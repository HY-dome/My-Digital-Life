import asyncio

import httpx
import pytest

from app.ai.contracts import ChatMessage, ModelRequest, ModelProviderError
from app.ai.providers import MockProvider, OpenAICompatibleProvider
from app.ai.router import ModelRouter


def request(model="test-model"):
    return ModelRequest(
        model=model,
        messages=[ChatMessage(role="user", content="Summarize the observation.")],
        request_id="test-request-1",
    )


def test_mock_provider_and_explicit_task_routing():
    router = ModelRouter(
        providers={"mock": MockProvider("simulated answer")},
        task_routes={"reflection": "mock", "planning": "mock"},
    )
    response = asyncio.run(router.complete("reflection", request()))
    assert response.provider == "mock"
    assert response.content == "simulated answer"
    assert response.request_id == "test-request-1"


def test_router_fails_closed_for_unconfigured_task():
    router = ModelRouter(providers={"mock": MockProvider()}, task_routes={})
    with pytest.raises(ModelProviderError):
        asyncio.run(router.complete("unmapped_task", request()))


def test_router_rejects_unknown_provider_route():
    with pytest.raises(ValueError):
        ModelRouter(providers={"mock": MockProvider()}, task_routes={"planning": "missing"})


def test_remote_provider_requires_https_and_secret():
    with pytest.raises(ValueError):
        OpenAICompatibleProvider(base_url="http://api.example.com/v1", api_key="secret")
    with pytest.raises(ValueError):
        OpenAICompatibleProvider(base_url="https://api.example.com/v1", api_key=" ")
    with pytest.raises(ValueError):
        OpenAICompatibleProvider(base_url="https://user:pass@example.com/v1", api_key="secret")


def test_openai_compatible_provider_maps_request_and_response():
    seen = {}

    async def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("Authorization")
        seen["body"] = __import__("json").loads(request.content)
        return httpx.Response(200, json={
            "model": "provider-model-v2",
            "choices": [{"message": {"content": "A concise reflection."}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
        })

    provider = OpenAICompatibleProvider(
        base_url="https://models.example.test/v1",
        api_key="test-secret",
        transport=httpx.MockTransport(handler),
    )
    response = asyncio.run(provider.complete(request("configured-model")))
    assert seen["url"] == "https://models.example.test/v1/chat/completions"
    assert seen["authorization"] == "Bearer test-secret"
    assert seen["body"]["model"] == "configured-model"
    assert response.model == "provider-model-v2"
    assert response.content == "A concise reflection."
    assert response.usage["total_tokens"] == 17


def test_openai_compatible_provider_does_not_leak_http_error_body():
    async def handler(request: httpx.Request):
        return httpx.Response(401, text="secret key rejected: test-secret")

    provider = OpenAICompatibleProvider(
        base_url="https://models.example.test/v1",
        api_key="test-secret",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ModelProviderError) as error:
        asyncio.run(provider.complete(request()))
    assert "test-secret" not in str(error.value)


def test_environment_router_supports_multiple_named_providers(monkeypatch):
    from app.ai.router import build_router_from_environment

    monkeypatch.setenv(
        "AI_PROVIDERS_JSON",
        '{"local_mock":{"type":"mock","response_text":"local response"},'
        '"backup_mock":{"type":"mock","response_text":"backup response"}}',
    )
    monkeypatch.setenv(
        "AI_TASK_ROUTES_JSON",
        '{"planning":"local_mock","reflection":"backup_mock"}',
    )
    monkeypatch.setenv("AI_DEFAULT_PROVIDER", "local_mock")
    router = build_router_from_environment()

    planning = asyncio.run(router.complete("planning", request()))
    reflection = asyncio.run(router.complete("reflection", request()))
    assert planning.provider == "local_mock"
    assert planning.content == "local response"
    assert reflection.provider == "backup_mock"
    assert reflection.content == "backup response"


def test_environment_router_rejects_missing_provider_secret(monkeypatch):
    from app.ai.router import build_router_from_environment

    monkeypatch.setenv(
        "AI_PROVIDERS_JSON",
        '{"remote":{"type":"openai_compatible","base_url":"https://models.example.test/v1",'
        '"api_key_env":"MISSING_AI_SECRET"}}',
    )
    monkeypatch.setenv("AI_TASK_ROUTES_JSON", "{}")
    monkeypatch.delenv("MISSING_AI_SECRET", raising=False)
    with pytest.raises(ValueError):
        build_router_from_environment()


def test_provider_capabilities_are_explicitly_text_only():
    from app.ai.contracts import ModelCapabilities

    provider = MockProvider()
    assert provider.capabilities.supports("text")
    assert not provider.capabilities.supports("image")
    assert not provider.capabilities.supports("audio")
    assert ModelCapabilities(modalities=frozenset({"text", "image"})).supports("image")


def test_perception_input_requires_consent_timezone_and_matching_media_type():
    from datetime import datetime, timezone
    from pydantic import ValidationError
    from app.ai.contracts import PerceptionInput

    valid = PerceptionInput(
        modality="image",
        media_ref="asset:camera-front:001",
        mime_type="image/webp",
        captured_at=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        source="camera-front",
        consent_granted=True,
        size_bytes=1024,
    )
    assert valid.media_ref == "asset:camera-front:001"

    base = valid.model_dump()
    base["consent_granted"] = False
    with pytest.raises(ValidationError):
        PerceptionInput.model_validate(base)

    base = valid.model_dump()
    base["captured_at"] = datetime(2026, 12, 26, 12, 0)
    with pytest.raises(ValidationError):
        PerceptionInput.model_validate(base)

    base = valid.model_dump()
    base["mime_type"] = "audio/webm"
    with pytest.raises(ValidationError):
        PerceptionInput.model_validate(base)

    base = valid.model_dump()
    base["media_ref"] = "https://untrusted.example/media"
    with pytest.raises(ValidationError):
        PerceptionInput.model_validate(base)


def test_audio_perception_input_requires_bounded_duration():
    from datetime import datetime, timezone
    from pydantic import ValidationError
    from app.ai.contracts import PerceptionInput

    payload = {
        "modality": "audio",
        "media_ref": "asset:mic:002",
        "mime_type": "audio/webm",
        "captured_at": datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        "source": "microphone",
        "consent_granted": True,
        "size_bytes": 2048,
        "duration_ms": 10_000,
    }
    assert PerceptionInput.model_validate(payload).duration_ms == 10_000
    payload["duration_ms"] = 10_001
    with pytest.raises(ValidationError):
        PerceptionInput.model_validate(payload)


def test_perception_findings_cannot_promote_inference_to_observed_fact():
    from pydantic import ValidationError
    from app.ai.contracts import PerceptionFinding

    observed = PerceptionFinding(
        kind="observation",
        statement="A chair-like shape is visible.",
        confidence=0.7,
        uncertainty="partially occluded",
        evidence_status="unverified_observation",
    )
    inferred = PerceptionFinding(
        kind="inference",
        statement="The object may be a chair.",
        confidence=0.6,
        uncertainty="shape is ambiguous",
        evidence_status="model_inference",
    )
    assert observed.evidence_status == "unverified_observation"
    assert inferred.evidence_status == "model_inference"

    with pytest.raises(ValidationError):
        PerceptionFinding(
            kind="inference",
            statement="The object is definitely a chair.",
            confidence=0.99,
            evidence_status="unverified_observation",
        )


def test_router_fails_closed_when_provider_lacks_multimodal_capability():
    from datetime import datetime, timezone
    from app.ai.contracts import PerceptionInput

    payload = PerceptionInput(
        modality="image",
        media_ref="asset:camera:003",
        mime_type="image/jpeg",
        captured_at=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        source="camera-front",
        consent_granted=True,
        size_bytes=3,
    )
    router = ModelRouter(providers={"text": MockProvider()}, task_routes={"perception": "text"})
    with pytest.raises(ModelProviderError):
        asyncio.run(router.perceive("perception", payload, b"img", model="vision-test"))


def test_router_dispatches_transient_media_to_capable_provider_and_checks_provenance():
    from datetime import datetime, timezone
    from app.ai.contracts import ModelCapabilities, PerceptionInput, PerceptionResult

    captured = {}
    class VisionProvider:
        name = "vision-test"
        capabilities = ModelCapabilities(modalities=frozenset({"text", "image"}))
        async def complete(self, request):
            raise AssertionError("text completion should not be called")
        async def perceive(self, perception_input, media_bytes, *, model):
            captured["bytes"] = media_bytes
            return PerceptionResult(
                media_ref=perception_input.media_ref,
                modality=perception_input.modality,
                source=perception_input.source,
                captured_at=perception_input.captured_at,
                provider=self.name,
                model="vision-fixture",
                findings=[],
            )

    payload = PerceptionInput(
        modality="image",
        media_ref="asset:camera:004",
        mime_type="image/jpeg",
        captured_at=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        source="camera-front",
        consent_granted=True,
        size_bytes=3,
    )
    router = ModelRouter(providers={"vision": VisionProvider()}, task_routes={"perception": "vision"})
    result = asyncio.run(router.perceive("perception", payload, b"img", model="vision-test"))
    assert result.media_ref == payload.media_ref
    assert result.findings == []
    assert captured["bytes"] == b"img"
    with pytest.raises(ModelProviderError):
        asyncio.run(router.perceive("perception", payload, b"wrong-size", model="vision-test"))


def test_audio_perception_input_requires_duration_metadata():
    from datetime import datetime, timezone
    from pydantic import ValidationError
    from app.ai.contracts import PerceptionInput

    with pytest.raises(ValidationError):
        PerceptionInput(
            modality="audio",
            media_ref="asset:mic:missing-duration",
            mime_type="audio/webm",
            captured_at=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
            source="microphone",
            consent_granted=True,
            size_bytes=100,
        )


def test_openai_compatible_vision_provider_sends_image_payload_and_validates_findings():
    from datetime import datetime, timezone
    from app.ai.contracts import PerceptionInput

    seen = {}
    async def handler(request):
        import json
        body = json.loads(request.content)
        seen["body"] = body
        return httpx.Response(200, json={
            "model": "vision-model-v1",
            "choices": [{"message": {"content": json.dumps({"findings": [{
                "kind": "observation",
                "statement": "A table is visible.",
                "confidence": 0.88,
                "uncertainty": "The far edge is partly occluded.",
                "evidence_status": "unverified_observation"
            }]})}}],
        })

    provider = OpenAICompatibleProvider(
        base_url="https://models.example.test/v1",
        api_key="vision-secret",
        transport=httpx.MockTransport(handler),
        modalities=["text", "image"],
    )
    perception_input = PerceptionInput(
        modality="image",
        media_ref="media:vision-fixture",
        mime_type="image/png",
        captured_at=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        source="camera-front",
        consent_granted=True,
        size_bytes=8,
    )
    result = asyncio.run(provider.perceive(perception_input, b"12345678", model="vision-model"))
    assert provider.capabilities.supports("image")
    assert result.provider == "openai_compatible"
    assert result.model == "vision-model-v1"
    assert result.findings[0].evidence_status == "unverified_observation"
    image_part = seen["body"]["messages"][1]["content"][1]
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/png;base64,")


def test_openai_compatible_provider_rejects_image_when_not_explicitly_enabled():
    provider = OpenAICompatibleProvider(
        base_url="https://models.example.test/v1",
        api_key="vision-secret",
    )
    assert provider.capabilities.supports("text")
    assert not provider.capabilities.supports("image")



def test_environment_router_only_enables_vision_when_declared(monkeypatch):
    from app.ai.router import build_router_from_environment

    monkeypatch.setenv("VISION_TEST_KEY", "vision-secret")
    monkeypatch.setenv(
        "AI_PROVIDERS_JSON",
        '{"vision":{"type":"openai_compatible","base_url":"https://models.example.test/v1",'
        '"api_key_env":"VISION_TEST_KEY","modalities":["text","image"]}}',
    )
    monkeypatch.setenv("AI_TASK_ROUTES_JSON", '{"perception":"vision"}')
    monkeypatch.setenv("AI_DEFAULT_PROVIDER", "vision")
    router = build_router_from_environment()
    assert router.providers["vision"].capabilities.supports("image")

    monkeypatch.setenv(
        "AI_PROVIDERS_JSON",
        '{"vision":{"type":"openai_compatible","base_url":"https://models.example.test/v1",'
        '"api_key_env":"VISION_TEST_KEY"}}',
    )
    text_only_router = build_router_from_environment()
    assert not text_only_router.providers["vision"].capabilities.supports("image")


def test_openai_compatible_provider_transcribes_and_analyzes_audio():
    from datetime import datetime, timezone
    from app.ai.contracts import PerceptionInput

    requests = []
    async def handler(request):
        requests.append((request.url.path, request.content))
        if request.url.path.endswith("/audio/transcriptions"):
            assert b"capture.wav" in request.content
            return httpx.Response(200, json={"text":"A person says hello."})
        return httpx.Response(200, json={"model":"audio-analysis-v1","choices":[{"message":{"content":__import__("json").dumps({"findings":[{"kind":"observation","statement":"The audio transcription contains a greeting.","confidence":0.78,"uncertainty":"Speech recognition may be imperfect.","evidence_status":"unverified_observation"}]})}}]})

    provider = OpenAICompatibleProvider(
        base_url="https://models.example.test/v1", api_key="audio-secret",
        transport=httpx.MockTransport(handler), modalities=["text", "audio"],
        audio_transcription_model="whisper-fixture",
    )
    wav = b"RIFF" + bytes(40)
    payload = PerceptionInput(
        modality="audio", media_ref="media:audio-test", mime_type="audio/wav",
        captured_at=datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc),
        source="microphone", consent_granted=True, size_bytes=len(wav), duration_ms=100,
    )
    result = asyncio.run(provider.perceive(payload, wav, model="audio-model"))
    assert result.modality == "audio"
    assert result.findings[0].evidence_status == "unverified_observation"
    assert [path for path, _ in requests] == ["/v1/audio/transcriptions", "/v1/chat/completions"]
    assert b"whisper-fixture" in requests[0][1]


def test_openai_compatible_provider_does_not_enable_audio_by_default():
    provider = OpenAICompatibleProvider(
        base_url="https://models.example.test/v1", api_key="text-secret",
    )
    assert provider.capabilities.supports("text")
    assert not provider.capabilities.supports("audio")


def test_router_prefers_modality_specific_perception_route():
    from datetime import datetime, timezone
    from app.ai.contracts import ModelCapabilities, PerceptionInput, PerceptionResult

    class ImageOnly:
        name = "image-only"
        capabilities = ModelCapabilities(modalities=frozenset({"text", "image"}))
        async def complete(self, request):
            raise AssertionError
        async def perceive(self, perception_input, media_bytes, *, model):
            return PerceptionResult(media_ref=perception_input.media_ref, modality="image", source=perception_input.source, captured_at=perception_input.captured_at, provider=self.name, model=model, findings=[])

    class AudioOnly:
        name = "audio-only"
        capabilities = ModelCapabilities(modalities=frozenset({"text", "audio"}))
        async def complete(self, request):
            raise AssertionError
        async def perceive(self, perception_input, media_bytes, *, model):
            return PerceptionResult(media_ref=perception_input.media_ref, modality="audio", source=perception_input.source, captured_at=perception_input.captured_at, provider=self.name, model=model, findings=[])

    captured = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    audio = PerceptionInput(modality="audio", media_ref="media:route-audio", mime_type="audio/wav", captured_at=captured, source="mic", consent_granted=True, size_bytes=4, duration_ms=1)
    router = ModelRouter(providers={"image": ImageOnly(), "audio": AudioOnly()}, task_routes={"perception":"image", "perception:audio":"audio"})
    result = asyncio.run(router.perceive("perception", audio, b"1234", model="audio-model"))
    assert result.provider == "audio-only"
