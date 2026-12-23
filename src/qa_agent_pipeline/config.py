"""Settings read from the environment and an optional `.env` file.

Role: one place for the `R2T_*` provider settings. Holds no secrets of its own and never writes files.
Used by `cli` (loads `.env` first), `providers` and `doctor`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> None:
    """Read KEY=VALUE lines from a .env file into the environment. Real environment variables win."""
    file = Path(path)
    if not file.is_file():
        return
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    """Provider choice and endpoints. Every field has an `R2T_*` environment variable (see `from_env`)."""

    provider: str = "claude"
    claude_mode: str = "cli"
    claude_model: str = "claude-sonnet-5-5"
    codex_bin: str = "codex"
    openai_base_url: str = "http://localhost:11434/v1"
    openai_model: str = ""
    openai_api_key: str = ""
    judge: str = ""
    judge_model: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from `R2T_*` variables; unset ones keep the defaults above."""
        e = os.environ.get
        return cls(
            provider=e("R2T_PROVIDER", cls.provider),
            claude_mode=e("R2T_CLAUDE_MODE", cls.claude_mode),
            claude_model=e("R2T_CLAUDE_MODEL", cls.claude_model),
            codex_bin=e("R2T_CODEX_BIN", cls.codex_bin),
            openai_base_url=e("R2T_OPENAI_BASE_URL", cls.openai_base_url),
            openai_model=e("R2T_OPENAI_MODEL", cls.openai_model),
            openai_api_key=e("R2T_OPENAI_API_KEY", cls.openai_api_key),
            judge=e("R2T_JUDGE", cls.judge),
            judge_model=e("R2T_JUDGE_MODEL", cls.judge_model),
        )
