"""Model provider interface. Ollama is the only provider; cloud adapters implement the same."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ModelInfo:
    name: str
    size_bytes: int
    # From the provider's own metadata; never assumed. None = provider did not say.
    vision: bool | None
    tools: bool | None
    context_length: int | None
    cloud: bool = False  # runs at a cloud provider: screenshots leave the computer
    provider: str = "Ollama"  # who runs it, shown in the model picker


class ModelError(Exception):
    """The provider is unreachable or returned an error."""


class ModelProvider(Protocol):
    async def list_models(self) -> list[ModelInfo]: ...

    async def load(self, model: str) -> None:
        """Load the model ahead of the first request (avoids paying load time on first use)."""
        ...

    def chat_stream(
        self,
        model: str,
        messages: list[dict[str, Any]],
        json_schema: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        """Yield response text as it is generated. Images go in messages as base64."""
        ...
