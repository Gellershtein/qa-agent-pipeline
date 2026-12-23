"""`qa-agent-pipeline doctor` and `qa-agent-pipeline init`: check the setup and say what to do next.

Outside the requirements -> report flow: it only inspects the environment and creates a local `.env`. It never calls
a model, never sends anything and never prints secret values. Called by `cli`.
"""

from __future__ import annotations

import os
import shutil
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import Settings

OK, WARN, FAIL = "ok", "warn", "fail"


@dataclass(frozen=True)
class Check:
    """One line of the report: `status` is ok / warn / fail, `hint` says what to do when it is not ok."""

    status: str
    name: str
    detail: str
    hint: str = ""


def _reachable(url: str) -> bool:
    """True when something answers at `url` within 2 seconds (any HTTP status counts)."""
    try:
        urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=2)
        return True
    except urllib.error.HTTPError:
        return True  # the server answered, only the path or the method was refused
    except (OSError, ValueError):
        return False


def _provider_checks(s: Settings, probe) -> list[Check]:
    """Checks for the model providers. `probe` is injected so tests do not touch the network. Never calls a model."""
    out = [Check(OK, "provider fake", "always available (canned answers, for demos and tests)")]
    if s.claude_mode == "api":
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        try:
            import anthropic  # noqa: F401
            sdk = True
        except ImportError:
            sdk = False
        out.append(Check(OK if has_key and sdk else WARN, "provider claude (api)",
                         f"key {'set' if has_key else 'missing'}, SDK {'installed' if sdk else 'missing'}",
                         "pip install -e '.[anthropic]' and set ANTHROPIC_API_KEY in .env"))
    else:
        found = shutil.which("claude")
        out.append(Check(OK if found else WARN, "provider claude (cli)", found or "the `claude` binary is not on PATH",
                         "install Claude Code and sign in, or use R2T_CLAUDE_MODE=api"))
    found = shutil.which(s.codex_bin)
    out.append(Check(OK if found else WARN, "provider codex", found or f"`{s.codex_bin}` is not on PATH", "optional"))
    if s.openai_model:
        up = probe(s.openai_base_url)
        out.append(Check(OK if up else WARN, "provider openai-compatible", f"{s.openai_base_url} {'answers' if up else 'does not answer'}",
                         "start the server (for example `ollama serve`) or fix R2T_OPENAI_BASE_URL"))
    else:
        out.append(Check(WARN, "provider openai-compatible", "R2T_OPENAI_MODEL is not set", "optional: set it to use Ollama, LM Studio or vLLM"))
    return out


def _connector_checks() -> list[Check]:
    """Checks that connector variables (Jira, Confluence, Qase, Telegram) are set; values are never printed."""
    e = os.environ.get
    out = []
    jira_rest = all(e(k) for k in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"))
    out.append(Check(OK if e("JIRA_PROJECT") else WARN, "Jira", f"project {e('JIRA_PROJECT') or 'not set'}; REST credentials {'set' if jira_rest else 'not set'}",
                     "set JIRA_PROJECT (MCP mode), plus JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN for REST mode and for Confluence"))
    conf = bool(e("CONFLUENCE_URL") or e("JIRA_BASE_URL"))
    out.append(Check(OK if conf and (e("CONFLUENCE_API_TOKEN") or e("JIRA_API_TOKEN")) else WARN, "Confluence source",
                     "ready" if conf else "not configured", "needed only for `run confluence:<page>`; see docs/connectors.md"))
    out.append(Check(OK if e("QASE_PROJECT") else WARN, "Qase", f"project {e('QASE_PROJECT') or 'not set'}; REST token {'set' if e('QASE_API_TOKEN') else 'not set'}",
                     "set QASE_PROJECT (MCP mode), plus QASE_API_TOKEN for REST mode"))
    bot = bool(e("TELEGRAM_BOT_TOKEN") and e("TELEGRAM_ALLOWED_CHATS"))
    out.append(Check(OK if bot else WARN, "Telegram bot", "ready" if bot else "token or allow-list missing", "needed only for `qa-agent-pipeline bot`"))
    return out


def run_checks(cwd: str | Path = ".", probe=_reachable) -> list[Check]:
    """All setup checks in display order: python, .env, providers, connectors."""
    cwd = Path(cwd)
    py_ok = sys.version_info >= (3, 10)
    checks = [Check(OK if py_ok else FAIL, "python", sys.version.split()[0], "Python 3.10 or newer is required")]
    env_file = cwd / ".env"
    checks.append(Check(OK if env_file.is_file() else WARN, ".env", "found" if env_file.is_file() else "not found",
                        "run `qa-agent-pipeline init` to create it from .env.example"))
    checks += _provider_checks(Settings.from_env(), probe)
    checks += _connector_checks()
    return checks


def usable_provider(checks: list[Check]) -> bool:
    """True when a real (non-fake) model provider is ready."""
    return any(c.status == OK and c.name.startswith("provider") and c.name != "provider fake" for c in checks)


def render(checks: list[Check]) -> str:
    """Format the checks as text and finish with the next step for the user."""
    mark = {OK: "[ok]  ", WARN: "[warn]", FAIL: "[FAIL]"}
    lines = [f"{mark[c.status]} {c.name}: {c.detail}" + (f"\n         -> {c.hint}" if c.status != OK and c.hint else "") for c in checks]
    if any(c.status == FAIL for c in checks):
        lines.append("\nFix the [FAIL] items first.")
    elif usable_provider(checks):
        lines.append("\nReady. Try: qa-agent-pipeline run examples/requirements.md")
    else:
        lines.append("\nNo real model is set up yet. You can still try everything with: qa-agent-pipeline run examples/requirements.md --provider fake")
    return "\n".join(lines)


def init_env(cwd: str | Path = ".", example: str | Path | None = None) -> Path:
    """Create .env from .env.example without overwriting an existing one."""
    cwd = Path(cwd)
    target = cwd / ".env"
    if target.exists():
        raise FileExistsError(f"{target} already exists; edit it instead")
    source = Path(example) if example else cwd / ".env.example"
    if not source.is_file():
        raise FileNotFoundError(f"{source} not found: run this in the project folder")
    target.write_text(source.read_text("utf-8"), encoding="utf-8")
    target.chmod(0o600)
    return target
