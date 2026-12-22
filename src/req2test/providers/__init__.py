"""Model backends behind one interface.

The pipeline asks `get_provider` for a backend by name (claude, codex, openai-compatible, fake) and only ever calls
`LLMProvider.complete`. Settings come from `config.Settings`; nothing here reads requirements or publishes anything."""

from __future__ import annotations

from ..config import Settings
from .base import LLMProvider, LLMResponse, ProviderError
from .claude import ClaudeProvider
from .codex import CodexProvider
from .fake import FakeProvider
from .openai_compat import OpenAICompatProvider

# Names accepted by `get_provider` and by the provider setting.
PROVIDER_NAMES = ("claude", "codex", "openai-compatible", "fake")


def get_provider(name: str | None = None, settings: Settings | None = None) -> LLMProvider:
    """Build a provider by name; defaults come from the environment. Claude is the default."""
    s = settings or Settings.from_env()
    name = name or s.provider
    if name == "claude":
        return ClaudeProvider(mode=s.claude_mode, model=s.claude_model)
    if name == "codex":
        return CodexProvider(binary=s.codex_bin)
    if name == "openai-compatible":
        return OpenAICompatProvider(s.openai_base_url, s.openai_model, s.openai_api_key)
    if name == "fake":
        return FakeProvider()
    raise ValueError(f"unknown provider {name!r}; choose from {', '.join(PROVIDER_NAMES)}")


__all__ = [
    "LLMProvider",
    "LLMResponse",
    "ProviderError",
    "ClaudeProvider",
    "CodexProvider",
    "FakeProvider",
    "OpenAICompatProvider",
    "PROVIDER_NAMES",
    "get_provider",
]
