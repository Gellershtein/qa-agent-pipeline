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
    assert seen["env"]["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1" and seen["env"]["CLAUDE_CODE_DISABLE_FILE_MENTIONS"] == "1"
    assert not Path(argv[argv.index("--system-prompt-file") + 1]).exists()  # the temporary file is removed


def test_codex_runs_non_interactively_without_approval_prompts(monkeypatch):
    from qa_agent_pipeline.providers import codex as codex_mod

    seen = {}

    def fake(cmd, text, env=None, cwd=None):
        seen.update(cmd=cmd, env=env, cwd=cwd, inside=list(Path(cwd).iterdir()))
        return "answer"

    monkeypatch.setattr(codex_mod, "run_cli", fake)
    monkeypatch.setenv("JIRA_API_TOKEN", "secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "own")
    assert codex_mod.CodexProvider().complete("sys", "hi").text == "answer"
    assert "JIRA_API_TOKEN" not in seen["env"] and "TELEGRAM_BOT_TOKEN" not in seen["env"] and seen["env"]["OPENAI_API_KEY"] == "own"
    assert seen["cwd"] != str(Path.cwd()) and seen["inside"] == [] and not Path(seen["cwd"]).exists()
    assert "approval_policy=\"never\"" in seen["cmd"] and seen["cmd"][-1] == "-"
    assert "--ignore-user-config" in seen["cmd"]  # the MCP servers of the person stay out


def _compat_answer(monkeypatch, choice):
    """Replace the HTTP call of the openai-compatible provider; returns the list of the request bodies it sent."""
    import io
    import json

    sent = []

    def answer(self, req, data=None, timeout=None):
        sent.append(json.loads(req.data))
        return io.BytesIO(json.dumps({"choices": [choice]}).encode())

    monkeypatch.setattr("urllib.request.OpenerDirector.open", answer)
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

    def slow(self, req, data=None, timeout=None):
        raise TimeoutError("timed out")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", slow)
    with pytest.raises(ProviderError, match="timed out"):
        OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p")


def test_openai_compatible_drops_reasoning_that_leaked_into_the_answer(monkeypatch):
    from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider

    _compat_answer(monkeypatch, {"message": {"content": "Let me think.\n## Verdict\n</think>\n\n## Summary\nok"}, "finish_reason": "stop"})
    assert OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p").text == "## Summary\nok"


def _claude_api(monkeypatch, create):
    """Install a stand-in for the `anthropic` package whose `messages.create` is `create`."""
    import sys
    from types import SimpleNamespace

    error = type("AnthropicError", (Exception,), {})
    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=lambda: client, AnthropicError=error))
    return error


def test_claude_api_refuses_a_cut_off_answer_and_takes_its_limit_from_the_environment(monkeypatch):
    from types import SimpleNamespace

    from qa_agent_pipeline.providers.claude import ClaudeProvider

    seen, reason = {}, ["end_turn"]

    def create(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(stop_reason=reason[0], content=[SimpleNamespace(type="text", text="half a document")])

    _claude_api(monkeypatch, create)
    monkeypatch.setenv("R2T_CLAUDE_MAX_TOKENS", "20000")
    assert ClaudeProvider(mode="api").complete("s", "p").text == "half a document" and seen["max_tokens"] == 20000
    reason[0] = "max_tokens"
    with pytest.raises(ProviderError, match="R2T_CLAUDE_MAX_TOKENS"):
        ClaudeProvider(mode="api").complete("s", "p")
    monkeypatch.setenv("R2T_CLAUDE_MAX_TOKENS", "many")
    with pytest.raises(ValueError):
        ClaudeProvider(mode="api")


def test_a_failed_claude_api_call_is_a_provider_error(monkeypatch):
    from qa_agent_pipeline.providers.claude import ClaudeProvider

    def create(**kwargs):
        raise error("overloaded")

    error = _claude_api(monkeypatch, create)
    with pytest.raises(ProviderError, match="overloaded"):
        ClaudeProvider(mode="api").complete("s", "p")


def test_the_bot_refuses_codex(monkeypatch, capsys):
    from qa_agent_pipeline.cli import main

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:x")
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "1")
    assert main(["bot", "--provider", "codex"]) == 1
    assert "codex" in capsys.readouterr().err


def test_openai_compatible_broken_answer_is_a_provider_error(monkeypatch):
    import http.client

    from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider

    def broken(self, req, data=None, timeout=None):
        raise http.client.IncompleteRead(b"half of the answer", 100)

    monkeypatch.setattr("urllib.request.OpenerDirector.open", broken)
    with pytest.raises(ProviderError, match="IncompleteRead") as failed:
        OpenAICompatProvider("http://localhost:1/v1", "m").complete("s", "p")
    assert "half of the answer" not in str(failed.value)


def test_openai_compatible_does_not_follow_a_redirect_with_the_key():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider

    seen = []

    class Redirects(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/other")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Redirects)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(ProviderError, match="302"):
            OpenAICompatProvider(f"http://127.0.0.1:{server.server_port}/v1", "m", "demo-key").complete("s", "p")
    finally:
        server.shutdown()
        server.server_close()
    assert seen == []
