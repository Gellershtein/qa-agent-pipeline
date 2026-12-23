from pathlib import Path

import pytest

from qa_agent_pipeline.providers import ProviderError, get_provider


def test_provider_registry():
    assert get_provider("fake").name == "fake"
    assert get_provider("claude").name == "claude"
    with pytest.raises(ValueError):
        get_provider("nope")


def test_claude_cli_call_is_hermetic(monkeypatch):
    from qa_agent_pipeline.providers import claude as claude_mod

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
    from qa_agent_pipeline.providers import codex as codex_mod

    seen = {}

    def fake(cmd, text):
        seen["cmd"] = cmd
        return "answer"

    monkeypatch.setattr(codex_mod, "run_cli", fake)
    assert codex_mod.CodexProvider().complete("sys", "hi").text == "answer"
    assert "approval_policy=\"never\"" in seen["cmd"] and seen["cmd"][-1] == "-"


def _compat_answer(monkeypatch, choice):
    """Replace the HTTP call of the openai-compatible provider; returns the list of the request bodies it sent."""
    import io
    import json

    sent = []

    def urlopen(req, timeout):
        sent.append(json.loads(req.data))
        return io.BytesIO(json.dumps({"choices": [choice]}).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return sent


def test_openai_compatible_limits_and_reasoning_come_from_the_environment(monkeypatch):
    from qa_agent_pipeline.providers.openai_compat import MAX_TOKENS, OpenAICompatProvider

    sent = _compat_answer(monkeypatch, {"message": {"content": "ok"}, "finish_reason": "stop"})
    monkeypatch.delenv("R2T_OPENAI_MAX_TOKENS", raising=False)
    monkeypatch.delenv("R2T_OPENAI_REASONING", raising=False)
    OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p")
    assert sent[0]["max_tokens"] == MAX_TOKENS and "reasoning_effort" not in sent[0]
    monkeypatch.setenv("R2T_OPENAI_MAX_TOKENS", "500")
    monkeypatch.setenv("R2T_OPENAI_REASONING", "none")
    OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p")
    assert sent[1]["max_tokens"] == 500 and sent[1]["reasoning_effort"] == "none"
    monkeypatch.setenv("R2T_OPENAI_MAX_TOKENS", "a lot")
    with pytest.raises(ValueError):
        OpenAICompatProvider("http://localhost:1/v1", "m")


def test_openai_compatible_refuses_an_answer_that_was_cut_off(monkeypatch):
    from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider

    _compat_answer(monkeypatch, {"message": {"content": "## Summary\nhalf of"}, "finish_reason": "length"})
    with pytest.raises(ProviderError, match="cut off"):
        OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p")


def test_openai_compatible_read_timeout_is_a_provider_error(monkeypatch):
    from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider

    def slow(req, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", slow)
    with pytest.raises(ProviderError, match="timed out"):
        OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p")


def test_openai_compatible_drops_reasoning_that_leaked_into_the_answer(monkeypatch):
    from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider

    _compat_answer(monkeypatch, {"message": {"content": "Let me think.\n## Verdict\n</think>\n\n## Summary\nok"}, "finish_reason": "stop"})
    assert OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p").text == "## Summary\nok"
