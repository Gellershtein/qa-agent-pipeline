"""The contract between the pipeline and any model backend.

The pipeline depends only on `LLMProvider.complete` and `LLMResponse`; concrete backends live in sibling modules.
A backend must raise `ProviderError` on failure and must not read or write pipeline artifacts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(RuntimeError):
    """A model backend failed (missing binary, HTTP error, empty output). `output` is what it had printed until then."""

    def __init__(self, message: str, output: str = "") -> None:
        super().__init__(message)
        self.output = output


class NotStarted(ProviderError):
    """The backend did no work at all, so nothing can have changed anywhere and the call may be repeated."""


@dataclass(frozen=True)
class LLMResponse:
    """One model answer: the text, the provider name and the model id (empty when the backend does not report one)."""

    text: str
    provider: str
    model: str = ""


class LLMProvider(ABC):
    """The only thing the pipeline knows about a model backend."""

    name: str = "abstract"

    @abstractmethod
    def complete(self, system: str, prompt: str, *, max_tokens: int | None = None) -> LLMResponse:
        """Run one prompt and return the model's text."""
