"""Explicit task-to-provider routing with no implicit credential fallback."""

from .contracts import ModelRequest, ModelResponse, ModelProvider, ModelProviderError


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
