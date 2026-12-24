"""Codex CLI backend: runs `codex exec -` and reads the answer from stdout.

Chosen by `get_provider("codex")`. It has no separate system channel, so the system prompt is placed before the user
prompt in one stdin text."""

from __future__ import annotations

import tempfile

from ._cli import clean_env, run_cli
from .base import LLMProvider, LLMResponse


# The keys of Codex itself: a sign-in through the environment needs them.
_OWN_KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY")


class CodexProvider(LLMProvider):
    """OpenAI Codex CLI; the prompt goes in on stdin (`codex exec -`)."""

    name = "codex"

    def __init__(self, binary: str = "codex") -> None:
        self.binary = binary

    def complete(self, system: str, prompt: str, *, max_tokens: int | None = None) -> LLMResponse:
        """Run the CLI with `system` and `prompt` joined on stdin. `max_tokens` is ignored: the CLI sets its own limit."""
        # Non-interactive: nobody can answer an approval prompt, and a text-only answer needs no tools.
        # The personal config.toml may connect MCP servers, which the sandbox does not limit; the sign-in is stored apart from it.
        cmd = [self.binary, "exec", "--ignore-user-config", "--config", 'approval_policy="never"', "--sandbox", "read-only",
               "--skip-git-repo-check", "-"]
        # Codex can read files, so it starts in an empty folder: a `.env` of the current folder is not next to it.
        with tempfile.TemporaryDirectory(prefix="qa-agent-pipeline-codex-") as empty:
            text = run_cli(cmd, f"{system}\n\n{prompt}", env=clean_env(keep=_OWN_KEYS), cwd=empty)
        return LLMResponse(text, self.name)
