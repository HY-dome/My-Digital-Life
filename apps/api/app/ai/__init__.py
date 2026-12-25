"""Provider-neutral AI interfaces for My Digital Life."""

from .contracts import ChatMessage, ModelRequest, ModelResponse, ModelProvider, ModelProviderError
from .router import ModelRouter, build_router_from_environment

__all__ = [
    "ChatMessage", "ModelRequest", "ModelResponse", "ModelProvider",
    "ModelProviderError", "ModelRouter", "build_router_from_environment",
]
