"""Stable provider-neutral model and multimodal perception contracts."""

from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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


class ModelCapabilities(BaseModel):
    """Explicit modality support; text-only is the safe default."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    modalities: frozenset[Literal["text", "image", "audio"]] = frozenset({"text"})

    def supports(self, modality: Literal["text", "image", "audio"]) -> bool:
        return modality in self.modalities


class PerceptionInput(BaseModel):
    """Metadata for an explicitly consented media asset stored outside model context.

    media_ref is an opaque server-side asset identifier, never a URL or raw payload.
    Raw media must not be copied into long-term memory by this contract.
    """

    model_config = ConfigDict(extra="forbid")

    modality: Literal["image", "audio"]
    media_ref: str = Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9._:-]+$")
    mime_type: Literal[
        "image/jpeg", "image/png", "image/webp",
        "audio/wav", "audio/mpeg", "audio/mp4", "audio/webm",
    ]
    captured_at: datetime
    source: str = Field(min_length=1, max_length=116)
    consent_granted: Literal[True]
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)
    duration_ms: int | None = Field(default=None, ge=1, le=30_000)

    @field_validator("captured_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must include a timezone")
        return value

    @field_validator("mime_type")
    @classmethod
    def mime_matches_modality(cls, value, info):
        modality = info.data.get("modality")
        if modality == "image" and not value.startswith("image/"):
            raise ValueError("image modality requires an image MIME type")
        if modality == "audio" and not value.startswith("audio/"):
            raise ValueError("audio modality requires an audio MIME type")
        return value

    @field_validator("duration_ms")
    @classmethod
    def duration_only_for_audio(cls, value, info):
        if value is not None and info.data.get("modality") != "audio":
            raise ValueError("duration_ms is only valid for audio media")
        return value

    @model_validator(mode="after")
    def audio_duration_is_required(self):
        if self.modality == "audio" and self.duration_ms is None:
            raise ValueError("audio media requires a bounded duration_ms")
        return self


class PerceptionFinding(BaseModel):
    """A model-produced interpretation that remains explicitly unverified."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["observation", "inference"]
    statement: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty: str = Field(default="", max_length=1000)
    evidence_status: Literal["unverified_observation", "model_inference"]

    @model_validator(mode="after")
    def evidence_status_matches_kind(self):
        expected = "unverified_observation" if self.kind == "observation" else "model_inference"
        if self.evidence_status != expected:
            raise ValueError("evidence_status must match finding kind")
        return self


class PerceptionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_ref: str = Field(min_length=1, max_length=256)
    modality: Literal["image", "audio"]
    source: str = Field(min_length=1, max_length=116)
    captured_at: datetime
    provider: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=128)
    findings: list[PerceptionFinding] = Field(default_factory=list, max_length=64)

    @field_validator("captured_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("captured_at must include a timezone")
        return value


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
    capabilities: ModelCapabilities

    async def complete(self, request: ModelRequest) -> ModelResponse:
        """Return one completion or raise ModelProviderError."""


class MultimodalPerceptionProvider(Protocol):
    """Provider that accepts transient media bytes for a declared modality."""

    name: str
    capabilities: ModelCapabilities

    async def perceive(
        self,
        perception_input: PerceptionInput,
        media_bytes: bytes,
        *,
        model: str,
    ) -> PerceptionResult:
        """Analyze consented media without persisting the raw bytes."""
