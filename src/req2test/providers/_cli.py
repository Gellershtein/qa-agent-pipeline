from __future__ import annotations

import shutil
import subprocess

from .base import ProviderError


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
