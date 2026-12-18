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

    def fake_run(argv, stdin_text, timeout=600):
        seen["argv"], seen["stdin"] = argv, stdin_text
        return "ok"

    monkeypatch.setattr(claude_mod, "run_cli", fake_run)
    res = claude_mod.ClaudeProvider(mode="cli", model="m").complete("SYSTEM TEXT", "USER TEXT")
    assert res.text == "ok" and seen["stdin"] == "USER TEXT"
    argv = seen["argv"]
    assert "--safe-mode" in argv and argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--system-prompt") + 1] == "SYSTEM TEXT"
