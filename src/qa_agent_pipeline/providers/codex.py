"""Codex CLI backend: runs `codex exec -` and reads the answer from stdout.

Chosen by `get_provider("codex")`. It has no separate system channel, so the system prompt is placed before the user
prompt in one stdin text."""

from __future__ import annotations

from ._cli import run_cli
from .base import LLMProvider, LLMResponse


class CodexProvider(LLMProvider):
    """OpenAI Codex CLI; the prompt goes in on stdin (`codex exec -`)."""

    name = "codex"

    def __init__(self, binary: str = "codex") -> None:
        self.binary = binary

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Run the CLI with `system` and `prompt` joined on stdin. `max_tokens` is ignored: the CLI sets its own limit."""
        # Non-interactive: nobody can answer an approval prompt, and a text-only answer needs no tools.
        cmd = [self.binary, "exec", "--config", 'approval_policy="never"', "--sandbox", "read-only", "-"]
        text = run_cli(cmd, f"{system}\n\n{prompt}")
        return LLMResponse(text, self.name)
