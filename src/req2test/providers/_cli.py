from __future__ import annotations

import os
import re
import shutil
import subprocess

from .base import ProviderError

# Variables that carry credentials: the model CLI does not need them, so it does not get them.
_SECRET_NAME = re.compile(r"^(JIRA_|QASE_|TELEGRAM_|R2T_)|(_TOKEN|_SECRET|_PASSWORD|_KEY)$")
_KEEP = re.compile(r"^(ANTHROPIC_|CLAUDE_)")


def clean_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for a model CLI: everything except credentials of other systems."""
    source = os.environ if environ is None else environ
    return {k: v for k, v in source.items() if _KEEP.match(k) or not _SECRET_NAME.search(k)}


def run_cli(argv: list[str], stdin_text: str, timeout: int = 600, env: dict[str, str] | None = None) -> str:
    """Run a CLI agent with the prompt on stdin and return stdout. `env` replaces the inherited environment."""
    if shutil.which(argv[0]) is None:
        raise ProviderError(f"binary not found on PATH: {argv[0]}")
    try:
        proc = subprocess.run(
            argv, input=stdin_text, capture_output=True, text=True, timeout=timeout, check=False, env=env
        )
    except subprocess.TimeoutExpired as exc:
        raise ProviderError(f"{argv[0]} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise ProviderError(f"{argv[0]} exited {proc.returncode}: {proc.stderr.strip()[:500]}")
    if not proc.stdout.strip():
        raise ProviderError(f"{argv[0]} returned empty output")
    return proc.stdout.strip()
