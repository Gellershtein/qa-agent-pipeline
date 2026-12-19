from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path

from ..providers._cli import clean_env, run_cli
from .errors import ConfigError

# prompt -> the agent's text answer
AgentRunner = Callable[[str], str]

# The only tools a publishing agent may be given: tools that create, plus one read needed to find the site id.
# Server names may hold single underscores (`claude_ai_Atlassian_Rovo`), never `__`, which separates the parts.
_ALLOWED_TOOL = re.compile(
    r"mcp__(?:[A-Za-z0-9-]|_(?!_))+__(create[A-Za-z0-9_]*|getAccessibleAtlassianResources)"
)
# Every built-in tool of the CLI. `--tools ""` already removes them; the deny list repeats it so a changed CLI
# default or a settings file cannot bring one back.
_DENIED_BUILTINS = (
    "Bash,BashOutput,KillShell,Edit,MultiEdit,Write,NotebookEdit,NotebookRead,Read,Glob,Grep,LS,"
    "WebFetch,WebSearch,Task,Agent,TodoWrite,ExitPlanMode,SlashCommand,Skill,PowerShell,Monitor"
)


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

    The call is confined: user settings and CLAUDE.md are not loaded (`--setting-sources project`), no built-in tool is
    available (`--tools ""`, and every one is also denied by name), and only one MCP server is connected: the config in
    R2T_MCP_CONFIG, or a minimal one generated for `mcp_server`. Without either the call is refused. The child
    process does not inherit Jira, Qase or Telegram credentials. The prompt goes in on stdin."""
    allowed = validate_tools(os.environ.get(tools_env, default_tools))
    model = model or os.environ.get("R2T_CLAUDE_MODEL", "claude-sonnet-5-5")

    def run(prompt: str) -> str:
        argv = ["claude", "-p", "--model", model, "--tools", "", "--allowedTools", allowed,
                "--disallowedTools", _DENIED_BUILTINS, "--setting-sources", "project"]
        config = os.environ.get("R2T_MCP_CONFIG")
        cleanup = None
        if not config and mcp_server:
            config = cleanup = mcp_config_file(*mcp_server)
        if not config:
            raise ConfigError("no MCP server configured for the publishing agent: set R2T_MCP_CONFIG to a config file")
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
