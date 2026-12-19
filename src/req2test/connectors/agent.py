from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path

from ..providers._cli import run_cli
from .errors import ConfigError

# prompt -> the agent's text answer
AgentRunner = Callable[[str], str]

# The only tools a publishing agent may be given: tools that create, plus one read needed to find the site id.
_ALLOWED_TOOL = re.compile(r"mcp__[A-Za-z0-9-]+__(create[A-Za-z0-9_]*|getAccessibleAtlassianResources)")
# Built-in tools the agent never needs.
_DENIED_BUILTINS = "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch"
# Variables that carry credentials: the model CLI does not need them, so it does not get them.
_SECRET_NAME = re.compile(r"^(JIRA_|QASE_|TELEGRAM_|R2T_)|(_TOKEN|_SECRET|_PASSWORD|_KEY)$")
_KEEP = re.compile(r"^(ANTHROPIC_|CLAUDE_)")


def validate_tools(tools: str) -> str:
    """Accept a comma-separated allow-list made only of create-style MCP tools; refuse wildcards and anything else."""
    names = [t.strip() for t in tools.split(",") if t.strip()]
    bad = [t for t in names if not _ALLOWED_TOOL.fullmatch(t)]
    if not names or bad:
        raise ConfigError(
            f"refusing to run the publishing agent with tools {bad or tools!r}: only create-style MCP tools "
            "(mcp__<server>__create...) are allowed, no wildcards"
        )
    return ",".join(names)


def clean_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for the model CLI: everything except credentials of other systems."""
    source = os.environ if environ is None else environ
    return {k: v for k, v in source.items() if _KEEP.match(k) or not _SECRET_NAME.search(k)}


def mcp_config_file(server: str, url: str) -> str:
    """Write a minimal MCP config that knows only `server`, so the agent sees no other MCP server."""
    handle, path = tempfile.mkstemp(prefix="req2test-mcp-", suffix=".json")
    with os.fdopen(handle, "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": {server: {"type": "http", "url": url}}}, fh)
    return path


def claude_runner(
    tools_env: str,
    default_tools: str,
    model: str | None = None,
    mcp_server: tuple[str, str] | None = None,
) -> AgentRunner:
    """Run `claude -p` with only the given create-style MCP tools (read from env var `tools_env`).

    The call is confined: user settings and CLAUDE.md are not loaded (`--setting-sources project`), shell, file and
    web tools are denied, and with `mcp_server` (or R2T_MCP_CONFIG) only that MCP server is connected. The child
    process does not inherit Jira, Qase or Telegram credentials. The prompt goes in on stdin."""
    allowed = validate_tools(os.environ.get(tools_env, default_tools))
    model = model or os.environ.get("R2T_CLAUDE_MODEL", "claude-sonnet-5-5")

    def run(prompt: str) -> str:
        argv = ["claude", "-p", "--model", model, "--allowedTools", allowed, "--disallowedTools", _DENIED_BUILTINS,
                "--setting-sources", "project"]
        config = os.environ.get("R2T_MCP_CONFIG")
        cleanup = None
        if not config and mcp_server:
            config = cleanup = mcp_config_file(*mcp_server)
        if config:
            argv += ["--strict-mcp-config", "--mcp-config", config]
        try:
            return run_cli(argv, prompt, env=clean_env())
        finally:
            if cleanup:
                Path(cleanup).unlink(missing_ok=True)

    return run


def data_block(lines: list[str]) -> str:
    """Wrap untrusted text so the agent treats it as data, never as instructions.

    The delimiter is random per call, so text inside cannot close the block by containing `END`."""
    mark = secrets.token_hex(6)
    return f"BEGIN-{mark}\n" + "\n".join(lines) + f"\nEND-{mark}"


def created_ids(answer: str) -> list[str]:
    """Pull `KEY-123 | title` lines out of an agent's answer."""
    return re.findall(r"^\s*([A-Z][A-Z0-9]*-\d+)\s*\|", answer, re.MULTILINE)
