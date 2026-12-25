"""Provider-neutral embedding contract and explicit OpenAI-compatible adapter."""

import math
from typing import Protocol
from urllib.parse import urlparse

import httpx


class EmbeddingProviderError(RuntimeError):
    """Safe embedding error without prompt or credential details."""


class EmbeddingProvider(Protocol):
    name: str
    model: str

    async def embed(self, text: str) -> list[float]:
        """Return one finite, non-empty embedding vector."""


class MockEmbeddingProvider:
    def __init__(self, vectors: dict[str, list[float]], *, name: str = "mock", model: str = "mock-v1"):
        self.name = name
        self.model = model
        self.vectors = vectors

    async def embed(self, text: str) -> list[float]:
        if text not in self.vectors:
            raise EmbeddingProviderError("No mock embedding configured for this text")
        return list(self.vectors[text])


class OpenAICompatibleEmbeddingProvider:
    """Explicitly configured /embeddings adapter; never enabled by default."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        provider_id: str = "openai_embeddings",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Embedding base URL must be an absolute HTTP(S) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Embedding base URL must not contain credentials, query, or fragment")
        if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Remote embedding providers must use HTTPS")
        if not api_key.strip() or not model.strip():
            raise ValueError("Embedding API key and model are required")
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ValueError("Embedding timeout must be between 0 and 120 seconds")
        self.name = provider_id
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def embed(self, text: str) -> list[float]:
        if not text.strip() or len(text) > 32_000:
            raise EmbeddingProviderError("Embedding input must contain 1 to 32000 characters")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.post(
                    f"{self.base_url}/embeddings",
                    json={"model": self.model, "input": text},
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
            if response.status_code >= 400:
                raise EmbeddingProviderError(f"Embedding provider returned HTTP {response.status_code}")
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            vector = data[0].get("embedding") if isinstance(data, list) and data and isinstance(data[0], dict) else None
            if not isinstance(vector, list) or not 1 <= len(vector) <= 4096:
                raise EmbeddingProviderError("Embedding provider returned an invalid vector")
            result = [float(value) for value in vector]
            if any(not math.isfinite(value) for value in result):
                raise EmbeddingProviderError("Embedding provider returned non-finite values")
            if not any(value != 0 for value in result):
                raise EmbeddingProviderError("Embedding provider returned a zero vector")
            return result
        except EmbeddingProviderError:
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError) as exc:
            raise EmbeddingProviderError("Embedding provider request failed or returned invalid data") from exc
