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
