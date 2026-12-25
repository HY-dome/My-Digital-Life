"""Explicit task-to-provider routing with no implicit credential fallback."""

import json
import os

from .contracts import (\n    ModelRequest, ModelResponse, ModelProvider, ModelProviderError,\n    PerceptionInput, PerceptionResult,\n)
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

    async def complete(self, task: str, request: ModelRequest) -> ModelResponse:
        provider_name = self.task_routes.get(task, self.default_provider)
        if provider_name is None:
            raise ModelProviderError(f"No AI provider is configured for task: {task}")
        provider = self.providers[provider_name]
        return await provider.complete(request)



def build_router_from_environment() -> ModelRouter:
    """Build configured providers from server environment variables.

    AI_PROVIDERS_JSON contains provider IDs, types, base URLs, and API-key
    environment-variable names. Secret values are never read from JSON config.
    """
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
            if not isinstance(key_env, str) or not key_env or not isinstance(base_url, str):
                raise ValueError(f"Provider {provider_id} requires base_url and api_key_env")
            api_key = os.getenv(key_env, "")
            providers[provider_id] = OpenAICompatibleProvider(
                base_url=base_url,
                api_key=api_key,
                timeout_seconds=timeout_seconds,
                provider_id=provider_id,
            )
        else:
            raise ValueError(f"Unsupported AI provider type for {provider_id}")
    default_provider = os.getenv("AI_DEFAULT_PROVIDER", "mock" if "mock" in providers else "")
    return ModelRouter(
        providers=providers,
        task_routes=task_routes,
        default_provider=default_provider or None,
    )
