from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(RuntimeError):
    """A model backend failed (missing binary, HTTP error, empty output)."""


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    model: str = ""


class LLMProvider(ABC):
    """The only thing the pipeline knows about a model backend."""

    name: str = "abstract"

    @abstractmethod
    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Run one prompt and return the model's text."""
