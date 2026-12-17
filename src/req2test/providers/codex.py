from __future__ import annotations

from ._cli import run_cli
from .base import LLMProvider, LLMResponse


class CodexProvider(LLMProvider):
    """OpenAI Codex CLI; the prompt goes in on stdin (`codex exec -`)."""

    name = "codex"

    def __init__(self, binary: str = "codex") -> None:
        self.binary = binary

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        text = run_cli([self.binary, "exec", "-"], f"{system}\n\n{prompt}")
        return LLMResponse(text, self.name)
