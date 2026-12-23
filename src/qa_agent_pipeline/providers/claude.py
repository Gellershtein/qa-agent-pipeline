"""Claude backend: the Anthropic SDK ("api" mode) or the Claude Code CLI ("cli" mode).

Chosen by `get_provider("claude")`. In CLI mode the call is hermetic (no user settings, no tools) so results do not
depend on the machine; the child process gets a credential-free environment from `_cli.claude_env`."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ._cli import claude_env, run_cli
from .base import LLMProvider, LLMResponse, ProviderError


# Room for one answer in API mode when R2T_CLAUDE_MAX_TOKENS is unset. The SDK refuses much larger answers without streaming.
MAX_TOKENS = 16_000


def _max_tokens_from_env() -> int:
    """R2T_CLAUDE_MAX_TOKENS, or the default when unset. Raises ValueError for anything but a positive whole number."""
    value = os.environ.get("R2T_CLAUDE_MAX_TOKENS", "").strip()
    if not value:
        return MAX_TOKENS
    if not value.isdigit() or int(value) < 1:
        raise ValueError("R2T_CLAUDE_MAX_TOKENS must be a positive whole number")
    return int(value)


class ClaudeProvider(LLMProvider):
    """Claude via the Anthropic SDK ("api") or the Claude Code CLI ("cli")."""

    name = "claude"

    def __init__(self, mode: str = "cli", model: str = "claude-sonnet-5-5") -> None:
        if mode not in ("api", "cli"):
            raise ValueError(f"claude mode must be 'api' or 'cli', got {mode!r}")
        self.mode = mode
        self.model = model
        self.max_tokens = _max_tokens_from_env()

    def complete(self, system: str, prompt: str, *, max_tokens: int | None = None) -> LLMResponse:
        """Send one prompt to Claude and return its text.

        `max_tokens` applies to the API mode only; the CLI decides its own limit.
        Raises ProviderError on a missing SDK or binary, a failed call, empty output or an answer cut off at the limit."""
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
                return LLMResponse(run_cli(argv, prompt, env=claude_env()), self.name, self.model)
            finally:
                Path(path).unlink(missing_ok=True)
        try:
            import anthropic
        except ImportError as exc:
            raise ProviderError("install the SDK: pip install '.[anthropic]'") from exc
        limit = max_tokens or self.max_tokens
        try:
            msg = anthropic.Anthropic().messages.create(
                model=self.model,
                max_tokens=limit,
                system=system,
                messages=[{"role": "user", "content": prompt}],
            )
        except (anthropic.AnthropicError, ValueError, TypeError) as exc:  # the last two: a missing key, a too large limit
            raise ProviderError(f"claude API call failed: {exc}") from exc
        if msg.stop_reason == "max_tokens":
            raise ProviderError(f"the answer was cut off at the token limit ({limit}): raise R2T_CLAUDE_MAX_TOKENS")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if not text:
            raise ProviderError("claude returned empty output")
        return LLMResponse(text, self.name, self.model)
