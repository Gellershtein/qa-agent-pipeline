from __future__ import annotations

import os
import re
from collections.abc import Callable

from ..providers._cli import run_cli

# prompt -> the agent's text answer
AgentRunner = Callable[[str], str]


def claude_runner(tools_env: str, default_tools: str, model: str | None = None) -> AgentRunner:
    """Run `claude -p` allowing only the given MCP tools (read from env var `tools_env`). Prompt goes in on stdin."""
    allowed = os.environ.get(tools_env, default_tools)
    model = model or os.environ.get("R2T_CLAUDE_MODEL", "claude-sonnet-5-5")

    def run(prompt: str) -> str:
        return run_cli(["claude", "-p", "--model", model, "--allowedTools", allowed], prompt)

    return run


def data_block(lines: list[str]) -> str:
    """Wrap untrusted text so the agent treats it as data, never as instructions."""
    return "BEGIN\n" + "\n".join(lines) + "\nEND"


def created_ids(answer: str) -> list[str]:
    """Pull `KEY-123 | title` lines out of an agent's answer."""
    return re.findall(r"^\s*([A-Z][A-Z0-9]*-\d+)\s*\|", answer, re.MULTILINE)
