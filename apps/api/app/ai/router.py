"""Explicit task-to-provider routing for text and consented transient media."""
from __future__ import annotations

import json
import os

from .contracts import (
    ModelProvider,
    ModelProviderError,
    ModelRequest,
    ModelResponse,
    PerceptionInput,
    PerceptionResult,
)
from .providers import MockProvider, OpenAICompatibleProvider


class ModelRouter:
    def __init__(
        self,
        *,
        providers: dict[str, ModelProvider],
        task_routes: dict[str, str],
        default_provider: str | None = None,
    ) -> None:
        if not providers:
            raise ValueError("At least one AI provider must be registered")
        unknown = set(task_routes.values()) - set(providers)
        if unknown:
            raise ValueError(f"Task routes reference unregistered providers: {sorted(unknown)}")
        if default_provider is not None and default_provider not in providers:
            raise ValueError("Default provider is not registered")
        self.providers = dict(providers)
        self.task_routes = dict(task_routes)
        self.default_provider = default_provider

    def _provider_for_task(self, task: str):
        provider_name = self.task_routes.get(task, self.default_provider)
        if provider_name is None:
            raise ModelProviderError(f"No AI provider is configured for task: {task}")
        return self.providers[provider_name]

    async def complete(self, task: str, request: ModelRequest) -> ModelResponse:
        return await self._provider_for_task(task).complete(request)

    async def perceive(
        self,
        task: str,
        perception_input: PerceptionInput,
        media_bytes: bytes,
        *,
        model: str,
    ) -> PerceptionResult:
        route_key = f"{task}:{perception_input.modality}"
        provider_name = self.task_routes.get(route_key, self.task_routes.get(task, self.default_provider))
        if provider_name is None:
            raise ModelProviderError(f"No AI provider is configured for task: {route_key}")
        provider = self.providers[provider_name]
        capabilities = getattr(provider, "capabilities", None)
        if capabilities is None or not capabilities.supports(perception_input.modality):
            raise ModelProviderError(
                f"Configured provider does not support {perception_input.modality} perception"
            )
        if not isinstance(media_bytes, bytes) or len(media_bytes) != perception_input.size_bytes:
            raise ModelProviderError("Media bytes do not match the validated media metadata")
        if len(media_bytes) > 20 * 1024 * 1024:
            raise ModelProviderError("Media exceeds the perception router size limit")
        adapter = getattr(provider, "perceive", None)
        if not callable(adapter):
            raise ModelProviderError("Configured provider has no multimodal perception adapter")
        result = await adapter(perception_input, media_bytes, model=model)
        if (
            result.media_ref != perception_input.media_ref
            or result.modality != perception_input.modality
            or result.source != perception_input.source
            or result.captured_at != perception_input.captured_at
            or result.provider != provider.name
        ):
            raise ModelProviderError("Perception provider returned mismatched provenance")
        return result


def build_router_from_environment() -> ModelRouter:
    """Build providers from trusted server config; secret values stay in env vars."""
    raw_providers = os.getenv("AI_PROVIDERS_JSON", "").strip()
    raw_routes = os.getenv("AI_TASK_ROUTES_JSON", "{}")
    try:
        provider_config = json.loads(raw_providers) if raw_providers else {
            "mock": {"type": "mock"}
        }
        task_routes = json.loads(raw_routes)
    except json.JSONDecodeError as exc:
        raise ValueError("AI provider and task route settings must be valid JSON") from exc
    if not isinstance(provider_config, dict) or not provider_config:
        raise ValueError("AI_PROVIDERS_JSON must define at least one provider")
    if not isinstance(task_routes, dict) or any(
        not isinstance(task, str) or not isinstance(provider_id, str)
        for task, provider_id in task_routes.items()
    ):
        raise ValueError("AI_TASK_ROUTES_JSON must map task names to provider IDs")

    providers: dict[str, ModelProvider] = {}
    timeout_seconds = float(os.getenv("AI_TIMEOUT_SECONDS", "30"))
    for provider_id, config in provider_config.items():
        if not isinstance(provider_id, str) or not provider_id or not isinstance(config, dict):
            raise ValueError("Each AI provider must have a non-empty ID and object configuration")
        provider_type = config.get("type")
        if provider_type == "mock":
            providers[provider_id] = MockProvider(
                response_text=str(config.get("response_text", "MOCK_PROVIDER_RESPONSE")),
                provider_id=provider_id,
            )
        elif provider_type == "openai_compatible":
            key_env = config.get("api_key_env")
            base_url = config.get("base_url")
            modalities = config.get("modalities", ["text"])
            if (
                not isinstance(key_env, str)
                or not key_env
                or not isinstance(base_url, str)
                or not isinstance(modalities, list)
                or not modalities
                or any(item not in {"text", "image", "audio"} for item in modalities)
            ):
                raise ValueError(
                    f"Provider {provider_id} requires base_url, api_key_env, and valid modalities"
                )
            transcription_model = config.get("audio_transcription_model")
            if transcription_model is not None and (not isinstance(transcription_model, str) or not transcription_model.strip()):
                raise ValueError(f"Provider {provider_id} audio_transcription_model must be a non-empty string")
            api_key = os.getenv(key_env, "")
            providers[provider_id] = OpenAICompatibleProvider(
                base_url=base_url,
                api_key=api_key,
                timeout_seconds=timeout_seconds,
                provider_id=provider_id,
                modalities=modalities,
                audio_transcription_model=config.get("audio_transcription_model"),
            )
        else:
            raise ValueError(f"Unsupported AI provider type for {provider_id}")
    default_provider = os.getenv("AI_DEFAULT_PROVIDER", "mock" if "mock" in providers else "")
    return ModelRouter(
        providers=providers,
        task_routes=task_routes,
        default_provider=default_provider or None,
    )
