"""Stable provider-neutral model request and response contracts."""

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    role: Literal["system", "developer", "user", "assistant"]
    content: str = Field(min_length=1, max_length=32_000)


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage] = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1, le=8192)
    request_id: str | None = Field(default=None, max_length=128)


class ModelResponse(BaseModel):
    provider: str
    model: str
    content: str
    request_id: str | None = None
    finish_reason: str | None = None
    usage: dict[str, int | float] = Field(default_factory=dict)


class ModelProviderError(RuntimeError):
    """Safe, provider-neutral error without credential or prompt contents."""


class ModelProvider(Protocol):
    name: str

    async def complete(self, request: ModelRequest) -> ModelResponse:
        """Return one completion or raise ModelProviderError."""
