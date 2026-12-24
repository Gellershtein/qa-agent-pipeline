"""Confined model agent that publishes tasks or test cases through an MCP server.

Publishing by agent is the optional alternative to the direct REST connectors. This module owns the safety box around
it: an allow-list of create-style tools only, no built-in tools, one MCP server, no credentials in the child
environment, untrusted text wrapped as data, and strict parsing of the agent's report. The agent is a courier for
text that has already been sanitised; it must never be able to read files, run commands or delete anything.
Used by `jira_mcp.py` and `qase_mcp.py`."""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from ..providers._cli import claude_env, run_cli
from ..providers.base import NotStarted, ProviderError
from .errors import ApiError, ConfigError, NothingCreated, PartialFailure


class AgentAnswer(str):
    """The agent's text together with what the runtime recorded: the results of its successful create calls (`created`)
    and whether it called a tool at all (`attempted`)."""

    created: tuple[str, ...] = ()
    attempted: bool = False

    def __new__(cls, text: str, created: tuple[str, ...], attempted: bool) -> "AgentAnswer":
        answer = super().__new__(cls, text)
        answer.created, answer.attempted = created, attempted
        return answer


# A runner takes one prompt and returns the agent's reply; tests inject a fake one.
# prompt -> the agent's text answer
AgentRunner = Callable[[str], str]

# The only tools a publishing agent may be given: tools that create, plus one read needed to find the site id.
# Server names may hold single underscores (`claude_ai_Atlassian_Rovo`), never `__`, which separates the parts.
_ALLOWED_TOOL = re.compile(
    r"mcp__(?:[A-Za-z0-9-]|_(?!_))+__(create[A-Za-z0-9_]*|qase_(?:case|suite)_create|getAccessibleAtlassianResources)"
)
# Names of tools allowed for the agent: `mcp__<server>__create*`, the two Qase tools that create a case or a suite
# (listed by name, because Qase puts the verb last), and the one site-id lookup.
# Every built-in tool of the CLI. `--tools ""` already removes them; the deny list repeats it so a changed CLI
# default or a settings file cannot bring one back.
_DENIED_BUILTINS = (
    "Bash,BashOutput,KillShell,Edit,MultiEdit,Write,NotebookEdit,NotebookRead,Read,Glob,Grep,LS,"
    "WebFetch,WebSearch,Task,Agent,TodoWrite,ExitPlanMode,SlashCommand,Skill,PowerShell,Monitor"
)


def validate_tools(tools: str) -> str:
    """Accept a comma-separated allow-list made only of create-style MCP tools; refuse wildcards and anything else.

    Why: the agent reads text that came from outside, so its tool set is the real limit on what an injection can do.
    Returns the cleaned list joined by commas. Raises ConfigError for an empty list or any name outside the pattern."""
    names = [t.strip() for t in tools.split(",") if t.strip()]
    bad = [t for t in names if not _ALLOWED_TOOL.fullmatch(t)]
    if not names or bad:
        raise ConfigError(
            f"refusing to run the publishing agent with tools {bad or tools!r}: only create-style MCP tools "
            "(mcp__<server>__create..., or qase_case_create and qase_suite_create) are allowed, no wildcards"
        )
    return ",".join(names)


def mcp_config_file(server: str, url: str) -> str:
    """Write a minimal MCP config that knows only `server` and return its path (the caller deletes the file).

    Why: a user-wide config could expose other servers (mail, files, chat) to a prompt-injected agent."""
    handle, path = tempfile.mkstemp(prefix="qa-agent-pipeline-mcp-", suffix=".json")
    with os.fdopen(handle, "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": {server: {"type": "http", "url": url}}}, fh)
    return path


# The connection to an MCP server can drop while its tool list loads; the agent then has nothing to call.
_CONNECT_ATTEMPTS = 3
_RETRY_PAUSE = 2.0  # seconds


def _events(output: str) -> list[dict]:
    """The JSON events of a CLI stream; other lines, and a last line that was cut off, are skipped."""
    events = []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _blocks(events: list[dict], role: str) -> list[dict]:
    """The content blocks of all messages of one role (`assistant` calls tools, `user` carries their results)."""
    found = []
    for event in events:
        content = (event.get("message") or {}).get("content") if event.get("type") == role else None
        found += [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
    return found


def created_results(output: str) -> tuple[str, ...]:
    """The results of the calls that created an item and succeeded, as text. Suites and lookups are not items.

    They come from the runtime, not from the model, so they prove what the agent only says."""
    events = _events(output)
    calls = {
        b.get("id") for b in _blocks(events, "assistant")
        if b.get("type") == "tool_use" and not re.search(r"suite|getAccessible", str(b.get("name")))
    }
    return tuple(
        _text(b.get("content")) for b in _blocks(events, "user")
        if b.get("type") == "tool_result" and b.get("tool_use_id") in calls and not b.get("is_error")
    )


def _called(output: str) -> bool:
    """Did the agent call any tool?"""
    return any(block.get("type") == "tool_use" for block in _blocks(_events(output), "assistant"))


def _text(content: object) -> str:
    """A tool result as text: it is a string or a list of text blocks."""
    if isinstance(content, list):
        return "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return str(content or "")


# The field that names the created item in an answer of Jira: `{"data": {"id": "10042", "key": "PROJ-7"}}`.
_KEY_FIELD = re.compile(r'"key"\s*:\s*"([A-Z][A-Z0-9_]*-\d+)"')


def _candidates(text: str, project_key: str) -> list[str]:
    """The keys that one create result can stand for, the most likely first; empty when none can be read.

    A `key` field settles it, also when it names another project. Otherwise a key of the project in the text counts, and the
    numeric `id` for a service that answers only with it (Qase: `{"id": 7}`)."""
    named = _KEY_FIELD.findall(text)
    if named:
        return sorted(named, key=lambda key: not key.startswith(f"{project_key}-"))  # the item before its parent
    words = re.findall(rf"\b{re.escape(project_key)}-\d+\b", text)
    return words + [f"{project_key}-{number}" for number in re.findall(r'"id"\s*:\s*"?(\d+)', text)]


def keys_in(results: tuple[str, ...], project_key: str) -> list[str]:
    """The keys of the items created in the project, one per readable result."""
    first = [found[0] for text in results if (found := _candidates(text, project_key))]
    return [key for key in dict.fromkeys(first) if key.startswith(f"{project_key}-")]


def agent_failure(exc: ProviderError, project_key: str, what: str) -> ApiError:
    """What a failed agent call means for the receipt: nothing was created for certain, or a half-finished write with the known keys."""
    if isinstance(exc, NotStarted):
        return NothingCreated(f"{what} failed: {exc}")
    keys = keys_in(created_results(exc.output), project_key)
    return PartialFailure(f"{what} failed: {exc}. Already created: {', '.join(keys) or 'unknown, check the remote project'}", keys)


def read_stream(output: str, allowed: str) -> tuple[str, bool]:
    """Split the CLI event stream into (final answer, may the call be repeated).

    Repeating is safe only when the stream proves that nothing was created: the session started without any allowed tool
    and no tool was called. The agent's own words are never used for this decision."""
    events = _events(output)
    start = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    final = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if start is None or final is None:
        raise ProviderError("the publishing agent returned no readable event stream; check the remote project before a new attempt", output)
    called = _called(output)
    has_tool = bool(set(allowed.split(",")) & set(start.get("tools") or []))
    return str(final.get("result") or ""), not has_tool and not called


def claude_runner(
    tools_env: str,
    default_tools: str,
    model: str | None = None,
    mcp_server: tuple[str, str] | None = None,
) -> AgentRunner:
    """Run `claude -p` with only the given create-style MCP tools (read from env var `tools_env`).

    The call is confined: it starts in an empty folder and without user settings (`--setting-sources project`), so no
    CLAUDE.md and no permission rule of the folder where the command was started reaches it. No built-in tool is
    available (`--tools ""`, and every one is also denied by name), and only one MCP server is connected: the config in
    R2T_MCP_CONFIG, or a minimal one generated for `mcp_server`. Without either the call is refused. The child
    process does not inherit Jira, Qase or Telegram credentials. The prompt goes in on stdin.
    When the MCP tools did not load and nothing was called, the call is repeated (see `read_stream`).

    Returns a function `prompt -> answer`. Raises ConfigError at once for a bad tool list and, when the function is
    called, for a missing MCP configuration."""
    allowed = validate_tools(os.environ.get(tools_env, default_tools))
    model = model or os.environ.get("R2T_CLAUDE_MODEL", "claude-sonnet-5-5")

    def run(prompt: str) -> str:
        """One confined `claude -p` call; the generated MCP config file is removed afterwards."""
        argv = ["claude", "-p", "--model", model, "--tools", "", "--allowedTools", allowed,
                "--disallowedTools", _DENIED_BUILTINS, "--setting-sources", "project", "--output-format", "stream-json", "--verbose"]
        config = os.environ.get("R2T_MCP_CONFIG")
        cleanup = None
        if not config and mcp_server:
            config = cleanup = mcp_config_file(*mcp_server)
        if not config:
            raise ConfigError("no MCP server configured for the publishing agent: set R2T_MCP_CONFIG to a config file")
        # the agent has another working folder, so a relative path is resolved here
        argv += ["--strict-mcp-config", "--mcp-config", os.path.abspath(config) if os.path.isfile(config) else config]
        try:
            for attempt in range(1, _CONNECT_ATTEMPTS + 1):
                with tempfile.TemporaryDirectory(prefix="qa-agent-pipeline-agent-", ignore_cleanup_errors=True) as empty:
                    output = run_cli(argv, prompt, env=claude_env(), cwd=empty)
                answer, repeat = read_stream(output, allowed)
                if not repeat:
                    return AgentAnswer(answer, created_results(output), _called(output))
                if attempt < _CONNECT_ATTEMPTS:
                    time.sleep(_RETRY_PAUSE)
            raise NotStarted(
                f"the MCP tools did not load in {_CONNECT_ATTEMPTS} attempts, nothing was created: check the server and its sign-in"
            )
        finally:
            if cleanup:
                Path(cleanup).unlink(missing_ok=True)

    return run


def data_block(lines: list[str]) -> str:
    """Wrap untrusted text so the agent treats it as data, never as instructions.

    The delimiter is random per call, so text inside cannot close the block by containing `END`."""
    mark = secrets.token_hex(6)
    return f"BEGIN-{mark}\n" + "\n".join(lines) + f"\nEND-{mark}"


# What an agent may put before a line although it was not asked to: a list marker, a table bar, code or bold marks.
_LEAD = r"^\s*(?:[-*]\s+|\d+[.)]\s+|\|\s*)?[`*]*"
# A report line for a created item: `PROJ-12 | title`.
_KEY_LINE = re.compile(_LEAD + r"([A-Z][A-Z0-9]*-\d+)[`*]*\s*\|")
# A report line for an item that failed: `FAILED | title | reason`.
_FAILED_LINE = re.compile(_LEAD + r"FAILED[`*]*\s*\|\s*([^|]*?)\s*(?:\|.*)?$")


def read_report(answer: str, project_key: str, titles: list[str], noun: str) -> list[str]:
    """Check an agent's answer line by line and return the created keys, one per item.

    The answer is untrusted text: only `KEY-n | title` and `FAILED | title | reason` lines count, every key must belong
    to `project_key`, none may repeat, and there must be exactly one per item. Anything else raises: a `PartialFailure`
    carrying the valid keys when some exist (so they are recorded), otherwise an `ApiError`.

    When the runtime recorded the tool calls (`AgentAnswer`), the words must match them: fewer successful create calls than
    reported keys, a key that no call returned, and an item more than asked for are errors, and only the keys from the results
    of the calls are kept. A result without a readable key proves nothing either way, so it alone is not an error."""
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
    proven = None
    if isinstance(answer, AgentAnswer):
        proven = keys_in(answer.created, project_key)
        readable = [found for text in answer.created if (found := _candidates(text, project_key))]
        foreign = list(dict.fromkeys(f[0] for f in readable if not f[0].startswith(f"{project_key}-")))
        unproven = [k for k in keys if not any(k in found for found in readable)]
        if len(answer.created) < len(keys):
            problems.append(f"only {len(answer.created)} create call(s) succeeded")
        elif len(unproven) > len(answer.created) - len(readable):
            problems.append(f"{', '.join(unproven[:3])} is not in the results of the create calls")
        if foreign:
            problems.append(f"{', '.join(foreign[:3])} was created outside project {project_key}")
        elif len(proven) > len(titles):
            problems.append(f"more {noun} were created than asked for")
        if problems:
            keys = [k for k in keys if k not in unproven]
    if not failed and not problems and len(keys) == len(titles):
        return keys
    keys = list(dict.fromkeys([*keys, *(proven or [])]))
    message = f"expected {len(titles)} created {noun}, the agent reported {len(keys)} valid"
    if problems:
        message += f" ({'; '.join(problems[:3])})"
    message += f":\n{answer[:500]}"
    if keys:
        at = failed[0] if failed else (titles[len(keys)] if len(keys) < len(titles) else "")
        raise PartialFailure(f"{message}\nAlready created: {', '.join(keys)}", keys, at)
    if isinstance(answer, AgentAnswer) and not answer.attempted:
        raise NothingCreated(message)
    raise ApiError(message)
