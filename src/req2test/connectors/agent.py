from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path

from ..providers._cli import run_cli
from .errors import ApiError, ConfigError, PartialFailure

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


_KEY_LINE = re.compile(r"^\s*([A-Z][A-Z0-9]*-\d+)\s*\|")
_FAILED_LINE = re.compile(r"^\s*FAILED\s*\|\s*([^|]*?)\s*(?:\|.*)?$")


def read_report(answer: str, project_key: str, titles: list[str], noun: str) -> list[str]:
    """Check an agent's answer line by line and return the created keys, one per item.

    The answer is untrusted text: only `KEY-n | title` and `FAILED | title | reason` lines count, every key must belong
    to `project_key`, none may repeat, and there must be exactly one per item. Anything else raises: a `PartialFailure`
    carrying the valid keys when some exist (so they are recorded), otherwise an `ApiError`."""
    keys: list[str] = []
    problems: list[str] = []
    failed: list[str] = []
    for line in answer.splitlines():
        found = _KEY_LINE.match(line)
        if found:
            key = found.group(1)
            if key.rsplit("-", 1)[0] != project_key:
                problems.append(f"key {key} is outside project {project_key}")
            elif key in keys:
                problems.append(f"key {key} is repeated")
            else:
                keys.append(key)
            continue
        miss = _FAILED_LINE.match(line)
        if miss:
            failed.append(miss.group(1))
    if len(keys) > len(titles):
        problems.append(f"more keys than {noun}")
    if not failed and not problems and len(keys) == len(titles):
        return keys
    message = f"expected {len(titles)} created {noun}, the agent reported {len(keys)} valid"
    if problems:
        message += f" ({'; '.join(problems[:3])})"
    message += f":\n{answer[:500]}"
    if keys:
        at = failed[0] if failed else (titles[len(keys)] if len(keys) < len(titles) else "")
        raise PartialFailure(f"{message}\nAlready created: {', '.join(keys)}", keys, at)
    raise ApiError(message)
