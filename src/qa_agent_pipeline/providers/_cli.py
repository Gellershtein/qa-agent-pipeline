"""Shared runner for model backends that are command-line programs (claude, codex).

Owns the subprocess call and the environment handed to it. It must never pass credentials of other systems to the
child process. Used by `claude.py`, `codex.py` and by the publishing agents in `connectors/agent.py`."""

from __future__ import annotations

import os
import re
import shutil
import subprocess

from .base import NotStarted, ProviderError

# Variables that carry credentials: the model CLI does not need them, so it does not get them.
# Matches names that look like credentials: known service prefixes or a _TOKEN/_SECRET/_PASSWORD/_KEY suffix.
_SECRET_NAME = re.compile(r"^(JIRA_|QASE_|TELEGRAM_|R2T_)|(_TOKEN|_SECRET|_PASSWORD|_KEY)$")
# Names the model CLI itself needs (its own API key and settings); kept even if they end in _KEY or _TOKEN.
_KEEP = re.compile(r"^(ANTHROPIC_|CLAUDE_)")


# The Claude CLI replaces `@path` in a prompt with the content of that file, even without tools. The prompt holds text
# from outside, so both switches are always on.
_NO_FILE_MENTIONS = {"CLAUDE_CODE_DISABLE_ATTACHMENTS": "1", "CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1"}


def claude_env() -> dict[str, str]:
    """The environment of every `claude` call: no credentials of other systems and no `@path` file mentions."""
    return {**clean_env(), **_NO_FILE_MENTIONS}


def clean_env(environ: dict[str, str] | None = None, keep: tuple[str, ...] = ()) -> dict[str, str]:
    """The environment for a model CLI: everything except credentials of other systems. `keep` names the CLI's own keys.

    Why: a prompt-injected model with shell-like reach could read Jira, Qase or Telegram secrets from its environment.
    The name filter is a heuristic; a secret stored under an unusual name would pass it."""
    source = os.environ if environ is None else environ
    return {k: v for k, v in source.items() if k in keep or _KEEP.match(k) or not _SECRET_NAME.search(k)}


def run_cli(argv: list[str], stdin_text: str, timeout: int = 600, env: dict[str, str] | None = None,
            cwd: str | None = None) -> str:
    """Run a CLI agent with the prompt on stdin and return stripped stdout. `env` replaces the inherited environment,
    `cwd` the working folder.

    The prompt goes on stdin, not argv, so it does not show up in the process list.
    Raises ProviderError if the binary is missing, the call times out, the exit code is non-zero or the output is empty."""
    if shutil.which(argv[0]) is None:
        raise NotStarted(f"binary not found on PATH: {argv[0]}")
    try:
        proc = subprocess.run(
            argv, input=stdin_text, capture_output=True, text=True, timeout=timeout, check=False, env=env, cwd=cwd
        )
    except subprocess.TimeoutExpired as exc:
        printed = exc.stdout or ""  # bytes even in text mode
        printed = printed.decode("utf-8", "replace") if isinstance(printed, bytes) else printed
        raise ProviderError(f"{argv[0]} timed out after {timeout}s", printed) from exc
    if proc.returncode != 0:
        raise ProviderError(f"{argv[0]} exited {proc.returncode}: {proc.stderr.strip()[:500]}", proc.stdout)
    if not proc.stdout.strip():
        raise ProviderError(f"{argv[0]} returned empty output")
    return proc.stdout.strip()
