"""Claude backend: the Anthropic SDK ("api" mode) or the Claude Code CLI ("cli" mode).

Chosen by `get_provider("claude")`. In CLI mode the call is hermetic (no user settings, no tools) so results do not
depend on the machine; the child process gets a credential-free environment from `_cli.clean_env`."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ._cli import clean_env, run_cli
from .base import LLMProvider, LLMResponse, ProviderError


class ClaudeProvider(LLMProvider):
    """Claude via the Anthropic SDK ("api") or the Claude Code CLI ("cli")."""

    name = "claude"

    def __init__(self, mode: str = "cli", model: str = "claude-sonnet-5-5") -> None:
        if mode not in ("api", "cli"):
            raise ValueError(f"claude mode must be 'api' or 'cli', got {mode!r}")
        self.mode = mode
        self.model = model

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Send one prompt to Claude and return its text.

        `max_tokens` applies to the API mode only; the CLI decides its own limit.
        Raises ProviderError on a missing SDK or binary, a failed call or empty output."""
        if self.mode == "cli":
            # Hermetic call: no CLAUDE.md, memory, skills, hooks or MCP servers from the user's setup, and no tools,
            # so the same input gives the same kind of answer on any machine. The agent prompt is the system prompt.
            # The system prompt (it holds the canary) goes in through a private temp file, not argv, which `ps` shows.
            handle, path = tempfile.mkstemp(prefix="qa-agent-pipeline-system-", suffix=".txt")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as fh:
                    fh.write(system)
                argv = ["claude", "-p", "--safe-mode", "--tools", "", "--model", self.model,
                        "--system-prompt-file", path]
                return LLMResponse(run_cli(argv, prompt, env=clean_env()), self.name, self.model)
            finally:
                Path(path).unlink(missing_ok=True)
        try:
            import anthropic
        except ImportError as exc:
            raise ProviderError("install the SDK: pip install '.[anthropic]'") from exc
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if not text:
            raise ProviderError("claude returned empty output")
        return LLMResponse(text, self.name, self.model)
