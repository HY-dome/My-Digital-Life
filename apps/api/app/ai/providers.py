"""Mock and OpenAI-compatible HTTP providers."""

from urllib.parse import urlparse

import httpx

from .contracts import ModelCapabilities, ModelRequest, ModelResponse, ModelProviderError


class MockProvider:
    name = "mock"
    capabilities = ModelCapabilities()

    def __init__(self, response_text: str = "MOCK_PROVIDER_RESPONSE", provider_id: str = "mock") -> None:
        self.response_text = response_text
        self.name = provider_id

    async def complete(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(
            provider=self.name,
            model=request.model,
            content=self.response_text,
            request_id=request.request_id,
            finish_reason="stop",
            usage={},
        )


class OpenAICompatibleProvider:
    capabilities = ModelCapabilities()

    """Adapter for chat-completions-compatible endpoints.

    The endpoint and API key must be supplied by trusted server configuration.
    HTTP is permitted only for loopback/local model servers; remote hosts require HTTPS.
    """

    name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        provider_id: str = "openai_compatible",
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("AI base URL must be an absolute HTTP(S) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("AI base URL must not contain credentials, query, or fragment")
        is_loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if parsed.scheme != "https" and not is_loopback:
            raise ValueError("Remote AI providers must use HTTPS")
        if not api_key.strip():
            raise ValueError("AI API key must not be empty")
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("AI timeout must be between 0 and 120 seconds")
        self.name = provider_id
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def complete(self, request: ModelRequest) -> ModelResponse:
        payload = {
            "model": request.model,
            "messages": [message.model_dump() for message in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
            if response.status_code >= 400:
                raise ModelProviderError(f"AI provider returned HTTP {response.status_code}")
            data = response.json()
            choices = data.get("choices") if isinstance(data, dict) else None
            if not isinstance(choices, list) or not choices:
                raise ModelProviderError("AI provider returned no completion choices")
            first = choices[0]
            message = first.get("message", {}) if isinstance(first, dict) else {}
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str):
                raise ModelProviderError("AI provider returned an unsupported content shape")
            raw_usage = data.get("usage", {})
            usage = {
                key: value
                for key, value in raw_usage.items()
                if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                and isinstance(value, (int, float))
            } if isinstance(raw_usage, dict) else {}
            return ModelResponse(
                provider=self.name,
                model=str(data.get("model") or request.model),
                content=content,
                request_id=request.request_id,
                finish_reason=first.get("finish_reason") if isinstance(first, dict) else None,
                usage=usage,
            )
        except ModelProviderError:
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise ModelProviderError("AI provider request failed or returned invalid JSON") from exc
