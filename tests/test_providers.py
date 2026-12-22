from pathlib import Path

import pytest

from req2test.providers import get_provider


def test_provider_registry():
    assert get_provider("fake").name == "fake"
    assert get_provider("claude").name == "claude"
    with pytest.raises(ValueError):
        get_provider("nope")


def test_claude_cli_call_is_hermetic(monkeypatch):
    from req2test.providers import claude as claude_mod

    seen = {}

    def fake_run(argv, stdin_text, timeout=600, env=None):
        seen.update(argv=argv, stdin=stdin_text, env=env, system=Path(argv[argv.index("--system-prompt-file") + 1]).read_text())
        return "ok"

    monkeypatch.setattr(claude_mod, "run_cli", fake_run)
    monkeypatch.setenv("JIRA_API_TOKEN", "secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key")
    res = claude_mod.ClaudeProvider(mode="cli", model="m").complete("SYSTEM TEXT canary: r2t-abc", "USER TEXT")
    assert res.text == "ok" and seen["stdin"] == "USER TEXT"
    argv = seen["argv"]
    assert "--safe-mode" in argv and argv[argv.index("--tools") + 1] == ""
    assert seen["system"] == "SYSTEM TEXT canary: r2t-abc"
    assert "--system-prompt" not in argv and not any("SYSTEM TEXT" in a or "r2t-abc" in a for a in argv)
    assert "JIRA_API_TOKEN" not in seen["env"] and "TELEGRAM_BOT_TOKEN" not in seen["env"]
    assert seen["env"]["ANTHROPIC_API_KEY"] == "key"
    assert not Path(argv[argv.index("--system-prompt-file") + 1]).exists()  # the temporary file is removed


def test_codex_runs_non_interactively_without_approval_prompts(monkeypatch):
    from req2test.providers import codex as codex_mod

    seen = {}

    def fake(cmd, text):
        seen["cmd"] = cmd
        return "answer"

    monkeypatch.setattr(codex_mod, "run_cli", fake)
    assert codex_mod.CodexProvider().complete("sys", "hi").text == "answer"
    assert "approval_policy=\"never\"" in seen["cmd"] and seen["cmd"][-1] == "-"
