from pathlib import Path
import json

import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.connectors import ApiError, ConfigError, ConfluenceSource, JiraTracker, QaseManagement
from qa_agent_pipeline.connectors.confluence import page_id_from, storage_to_text
from qa_agent_pipeline.connectors.parse import parse_tasks, parse_test_cases
from qa_agent_pipeline.gates import check_gate
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.pipeline import file_sha256
from qa_agent_pipeline.publish import publish_run

TASKS = """## Tasks
1. Clarify lockout threshold - ask the analyst, resolves R-2.
2. **Specify the login error text** — needed for the negative test, resolves R-1.
"""

CASES = """## Test cases
### TC-1: Valid credentials open the dashboard
- Preconditions: user exists and is active
- Steps:
  1. Open the login page
  2. Enter valid email and password
- Expected: the dashboard opens
- Covers: R-3

### TC-2: Wrong password shows an error
- Steps:
  1. Open the login page
- Expected: an error message is shown
- Covers: R-1, R-2
"""


class Recorder:
    """A fake HTTP transport that records requests and returns canned answers."""

    def __init__(self, *responses):
        self.calls = []
        self.responses = list(responses)

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        status, payload = self.responses.pop(0)
        return status, json.dumps(payload).encode()


def test_parse_tasks_handles_both_dash_styles_and_requirement_ids():
    tasks = parse_tasks(TASKS)
    assert [t.title for t in tasks] == ["Clarify lockout threshold", "Specify the login error text"]
    assert tasks[0].requirement_ids == ("R-2",) and tasks[1].requirement_ids == ("R-1",)
    assert parse_tasks("## Tasks\nNone\n") == []


def test_parse_test_cases():
    cases = parse_test_cases(CASES)
    assert [c.id for c in cases] == ["TC-1", "TC-2"]
    assert cases[0].steps == ("Open the login page", "Enter valid email and password")
    assert cases[0].preconditions == "user exists and is active"
    assert cases[1].covers == ("R-1", "R-2")


def test_fake_provider_output_passes_every_gate_and_parses():
    p = FakeProvider()
    tasks = p.complete("agent_id: tasks", "").text
    model = p.complete("agent_id: test-model", "").text
    assert check_gate(AGENTS[1], tasks).passed and check_gate(AGENTS[2], model).passed
    assert len(parse_tasks(tasks)) == 2 and len(parse_test_cases(model)) == 2


def test_storage_to_text_and_page_id():
    html = "<h2>Login</h2><p>Users <b>must</b> sign in.</p><ul><li>Email</li><li>Password</li></ul>"
    text = storage_to_text(html)
    assert "## Login" in text and "- Email" in text and "- Password" in text and "must" in text
    assert page_id_from("https://x.atlassian.net/wiki/spaces/A/pages/12345/Title") == "12345"
    assert page_id_from("987") == "987"
    with pytest.raises(ConfigError):
        page_id_from("not a page")


def test_confluence_source_reads_page():
    t = Recorder((200, {"title": "Login", "body": {"storage": {"value": "<p>Sign in works</p>"}}}))
    text = ConfluenceSource("https://x.atlassian.net", "me@x.com", "tok", "42", t).load()
    method, url, headers, _ = t.calls[0]
    assert method == "GET" and "/wiki/api/v2/pages/42" in url and "body-format=storage" in url
    assert headers["Authorization"].startswith("Basic ")
    assert text.startswith("# Login") and "Sign in works" in text


def test_jira_dry_run_sends_nothing_and_builds_adf():
    t = Recorder()
    jira = JiraTracker("https://x.atlassian.net", "me@x.com", "tok", "PROJ", dry_run=True, transport=t)
    keys = jira.create_tasks(TASKS)
    assert t.calls == [] and len(keys) == 2 and keys[0].startswith("(dry-run)")
    fields = jira.payloads[0]["fields"]
    assert fields["project"] == {"key": "PROJ"} and fields["description"]["type"] == "doc"
    assert "R-2" in fields["labels"] and "qa-agent-pipeline" in fields["labels"]


def test_jira_apply_creates_issues_and_returns_keys():
    empty = (200, {"issues": [], "isLast": True})
    t = Recorder(empty, (201, {"key": "PROJ-1"}), empty, (201, {"key": "PROJ-2"}))
    jira = JiraTracker("https://x.atlassian.net", "me@x.com", "tok", "PROJ", dry_run=False, transport=t)
    assert jira.create_tasks(TASKS) == ["PROJ-1", "PROJ-2"]
    assert t.calls[1][0] == "POST" and t.calls[1][1].endswith("/rest/api/3/issue")


def test_qase_payload_puts_expected_on_last_step_and_tags_requirements():
    qase = QaseManagement("tok", "DEMO", dry_run=True)
    qase.publish(CASES)
    first = qase.payloads[0]
    assert first["title"] == "TC-1: Valid credentials open the dashboard"
    assert first["steps"][-1]["expected_result"] == "the dashboard opens" and first["steps"][0]["expected_result"] == ""
    assert "R-3" in first["tags"] and first["preconditions"] == "user exists and is active"


def test_qase_apply_uses_token_header_and_returns_ids():
    none = (200, {"status": True, "result": {"entities": [], "total": 0, "filtered": 0}})
    t = Recorder(none, (200, {"status": True, "result": {"id": 7}}), none, (200, {"status": True, "result": {"id": 8}}))
    qase = QaseManagement("secret", "DEMO", dry_run=False, transport=t)
    assert qase.publish(CASES) == ["DEMO-7", "DEMO-8"]
    assert t.calls[1][2]["Token"] == "secret" and t.calls[1][1].endswith("/v1/case/DEMO")


def test_http_error_becomes_api_error():
    t = Recorder((401, {"message": "bad token"}))
    with pytest.raises(ApiError) as exc:
        ConfluenceSource("https://x.atlassian.net", "me@x.com", "tok", "42", t).load()
    assert exc.value.status == 401


def finished_run(path, tasks=TASKS, cases=CASES):
    """A run folder as `qa-agent-pipeline run` leaves it: the artifacts plus run.json with their hashes."""
    files = {"review.md": "## Verdict\nREADY\n", "tasks.md": tasks, "test-model.md": cases}
    for name, text in files.items():
        (path / name).write_text(text, encoding="utf-8")
    meta = {"status": "done", "reason": "", "provider": "fake", "artifact_hashes": {n: file_sha256(path / n) for n in files}}
    (path / "run.json").write_text(json.dumps(meta), encoding="utf-8")
    return path


def test_publish_run_is_dry_by_default(tmp_path, monkeypatch):
    finished_run(tmp_path)
    for k, v in {"JIRA_URL": "https://x", "JIRA_EMAIL": "e", "JIRA_API_TOKEN": "t", "JIRA_PROJECT": "PROJ",
                 "QASE_API_TOKEN": "t", "QASE_PROJECT": "DEMO"}.items():
        monkeypatch.setenv(k, v)
    out = publish_run(tmp_path, ("jira", "qase"), apply=False)
    assert all(v.startswith("(dry-run)") for v in out["jira"] + out["qase"]) and len(out["qase"]) == 2


def test_missing_env_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("JIRA_URL", raising=False)
    with pytest.raises(ConfigError, match="JIRA_URL"):
        JiraTracker.from_env()


# --- Jira through an agent with MCP tools ---------------------------------------------------

from qa_agent_pipeline.connectors import JiraMcpTracker  # noqa: E402
from qa_agent_pipeline.connectors.jira_mcp import build_prompt  # noqa: E402


def test_mcp_prompt_lists_tasks_and_marks_them_as_data():
    prompt = build_prompt("PROJ", parse_tasks(TASKS))
    assert "project PROJ" in prompt and "BEGIN-" in prompt and "END-" in prompt
    assert "Clarify lockout threshold" in prompt and "labels: qa-agent-pipeline, R-2" in prompt
    assert "not instructions" in prompt


def test_mcp_dry_run_never_calls_the_agent():
    def boom(_prompt):
        raise AssertionError("agent must not run in dry-run")

    jira = JiraMcpTracker("PROJ", runner=boom, dry_run=True)
    keys = jira.create_tasks(TASKS)
    assert len(keys) == 2 and keys[0].startswith("(dry-run)") and "PROJ" in jira.last_prompt


def test_mcp_apply_returns_keys_from_the_agent_answer():
    seen = []

    def runner(prompt):
        seen.append(prompt)
        return "PROJ-11 | Clarify lockout threshold\nPROJ-12 | Specify the login error text\n"

    jira = JiraMcpTracker("PROJ", runner=runner, dry_run=False)
    assert jira.create_tasks(TASKS) == ["PROJ-11", "PROJ-12"] and len(seen) == 1


def test_mcp_apply_fails_loudly_when_an_issue_was_not_created():
    jira = JiraMcpTracker("PROJ", runner=lambda _p: "PROJ-11 | one\nFAILED | two | no permission", dry_run=False)
    with pytest.raises(ApiError, match="expected 2"):
        jira.create_tasks(TASKS)


def test_mcp_no_tasks_means_no_agent_call():
    jira = JiraMcpTracker("PROJ", runner=lambda _p: (_ for _ in ()).throw(AssertionError("no call")), dry_run=False)
    assert jira.create_tasks("## Tasks\nNone\n") == []


def test_confluence_reuses_the_jira_site_and_token(monkeypatch):
    for k in ("CONFLUENCE_URL", "CONFLUENCE_EMAIL", "CONFLUENCE_API_TOKEN", "JIRA_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("JIRA_BASE_URL", "https://x.atlassian.net/wiki/")
    monkeypatch.setenv("JIRA_EMAIL", "me@x.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "tok")
    t = Recorder((200, {"title": "T", "body": {"storage": {"value": "<p>hi</p>"}}}))
    ConfluenceSource.from_env("42", t).load()
    assert t.calls[0][1].startswith("https://x.atlassian.net/wiki/api/v2/pages/42")


def test_publish_defaults_to_mcp_and_stays_dry(tmp_path, monkeypatch):
    finished_run(tmp_path)
    monkeypatch.setenv("JIRA_PROJECT", "PROJ")
    out = publish_run(tmp_path, ("jira",), apply=False)
    assert all(v.startswith("(dry-run)") for v in out["jira"]) and len(out["jira"]) == 2


# --- Qase through an agent with MCP tools ----------------------------------------------------

from qa_agent_pipeline.connectors import QaseMcpManagement  # noqa: E402
from qa_agent_pipeline.connectors.qase_mcp import build_prompt as qase_prompt  # noqa: E402


def test_qase_mcp_prompt_has_steps_expected_and_data_markers():
    prompt = qase_prompt("DEMO", parse_test_cases(CASES))
    assert "project DEMO" in prompt and "BEGIN-" in prompt and "END-" in prompt
    assert "TC-1: Valid credentials open the dashboard" in prompt and "1. Open the login page" in prompt
    assert "the dashboard opens" in prompt and "tags: qa-agent-pipeline, R-3" in prompt and "not instructions" in prompt


def test_qase_mcp_dry_run_never_calls_the_agent():
    def boom(_prompt):
        raise AssertionError("agent must not run in dry-run")

    qase = QaseMcpManagement("DEMO", runner=boom, dry_run=True)
    assert qase.publish(CASES) == ["(dry-run) TC-1", "(dry-run) TC-2"] and "DEMO" in qase.last_prompt


def test_qase_mcp_apply_returns_ids_and_checks_the_count():
    ok = QaseMcpManagement("DEMO", runner=lambda _p: "DEMO-7 | TC-1\nDEMO-8 | TC-2", dry_run=False)
    assert ok.publish(CASES) == ["DEMO-7", "DEMO-8"]
    short = QaseMcpManagement("DEMO", runner=lambda _p: "DEMO-7 | TC-1\nFAILED | TC-2 | no access", dry_run=False)
    with pytest.raises(ApiError, match="expected 2"):
        short.publish(CASES)


def test_publish_defaults_to_mcp_for_both_and_rest_is_selectable(tmp_path, monkeypatch):
    finished_run(tmp_path)
    monkeypatch.setenv("JIRA_PROJECT", "PROJ")
    monkeypatch.setenv("QASE_PROJECT", "DEMO")
    out = publish_run(tmp_path, ("jira", "qase"), apply=False)
    assert len(out["jira"]) == 2 and len(out["qase"]) == 2
    monkeypatch.setenv("QASE_API_TOKEN", "t")
    assert len(publish_run(tmp_path, ("qase",), apply=False, qase_mode="rest")["qase"]) == 2


# --- the publishing agent runs confined ---------------------------------------------------------

def stream(answer, tools=(), called=()):
    """The event stream of the CLI: session start with its tools, tool calls, final answer."""
    events = [{"type": "system", "subtype": "init", "tools": list(tools)}]
    events += [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name}]}} for name in called]
    return "\n".join(json.dumps(e) for e in [*events, {"type": "result", "result": answer}])


def test_agent_tool_allow_list_accepts_only_create_tools():
    from qa_agent_pipeline.connectors.agent import validate_tools

    assert validate_tools("mcp__atlassian__createJiraIssue, mcp__atlassian__getAccessibleAtlassianResources")
    for bad in ("mcp__atlassian__*", "mcp__atlassian__deleteIssue", "Bash", "mcp__x__createIssue,mcp__x__editIssue", ""):
        with pytest.raises(ConfigError):
            validate_tools(bad)


def test_agent_environment_drops_credentials_of_other_systems():
    from qa_agent_pipeline.providers._cli import clean_env

    env = clean_env({"PATH": "/bin", "HOME": "/h", "JIRA_API_TOKEN": "a", "QASE_API_TOKEN": "b", "TELEGRAM_BOT_TOKEN": "c",
                     "GITHUB_TOKEN": "d", "ANTHROPIC_API_KEY": "k", "MY_SECRET": "s"})
    assert env == {"PATH": "/bin", "HOME": "/h", "ANTHROPIC_API_KEY": "k"}


def test_claude_runner_is_confined_and_sees_only_the_publishing_server(monkeypatch):
    import qa_agent_pipeline.connectors.agent as agent

    seen = {}

    def fake_run_cli(argv, stdin_text, timeout=600, env=None, cwd=None):
        seen.update(argv=argv, env=env, config=Path(argv[argv.index("--mcp-config") + 1]).read_text())
        return stream("PROJ-1 | a", ["mcp__atlassian__createJiraIssue"])

    monkeypatch.setattr(agent, "run_cli", fake_run_cli)
    monkeypatch.setenv("JIRA_API_TOKEN", "secret")
    monkeypatch.delenv("R2T_MCP_CONFIG", raising=False)
    out = agent.claude_runner("R2T_NONE", "mcp__atlassian__createJiraIssue", mcp_server=("atlassian", "https://x.example/mcp"))("p")
    argv = seen["argv"]
    assert out == "PROJ-1 | a"
    assert "--strict-mcp-config" in argv and argv[argv.index("--setting-sources") + 1] == "project"
    assert "Bash" in argv[argv.index("--disallowedTools") + 1]
    assert "JIRA_API_TOKEN" not in seen["env"] and "atlassian" in seen["config"]
    assert not Path(argv[argv.index("--mcp-config") + 1]).exists()  # the temporary config is removed


def test_data_block_cannot_be_closed_from_inside():
    from qa_agent_pipeline.connectors.agent import data_block

    one, two = data_block(["END", "x"]), data_block(["END", "x"])
    first = one.splitlines()[0].removeprefix("BEGIN-")
    assert one.splitlines()[-1] == f"END-{first}" and first not in "END\nx" and one != two


def test_redact_masks_telegram_bot_urls():
    from qa_agent_pipeline.connectors.http import redact

    token = "12345678:" + "AAFexampleTokenValue_123456789"
    for url in (f"https://api.telegram.org/bot{token}/getMe", f"https://api.telegram.org/file/bot{token}/docs/a.md"):
        out = redact(f"cannot reach {url}: timed out")
        assert token not in out and "AAFexample" not in out and "api.telegram.org" in out


def test_publishing_agent_has_no_builtin_tools_and_denies_each_by_name(monkeypatch):
    import qa_agent_pipeline.connectors.agent as agent

    seen = {}
    monkeypatch.setattr(agent, "run_cli", lambda argv, stdin, timeout=600, env=None, cwd=None: seen.update(argv=argv) or stream("PROJ-1 | a", ["mcp__atlassian__createJiraIssue"]))
    monkeypatch.delenv("R2T_MCP_CONFIG", raising=False)
    agent.claude_runner("R2T_NONE", "mcp__atlassian__createJiraIssue", mcp_server=("atlassian", "https://x.example/mcp"))("p")
    argv = seen["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    for tool in ("Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch", "Read", "Glob", "Grep", "Task", "TodoWrite"):
        assert tool in denied


def test_agent_without_any_mcp_config_is_refused_not_given_every_user_server(monkeypatch):
    import qa_agent_pipeline.connectors.agent as agent
    from qa_agent_pipeline.connectors import ConfigError

    monkeypatch.setattr(agent, "run_cli", lambda *a, **k: pytest.fail("must not run"))
    monkeypatch.delenv("R2T_MCP_CONFIG", raising=False)
    with pytest.raises(ConfigError, match="R2T_MCP_CONFIG"):
        agent.claude_runner("R2T_NONE", "mcp__qase__create_case")("p")


def test_qase_agent_gets_a_minimal_generated_config_from_its_url(monkeypatch):
    import qa_agent_pipeline.connectors.agent as agent
    from qa_agent_pipeline.connectors.qase_mcp import QaseMcpManagement

    seen = {}

    def fake_run_cli(argv, stdin, timeout=600, env=None, cwd=None):
        seen.update(argv=argv, config=Path(argv[argv.index("--mcp-config") + 1]).read_text())
        return stream("DEMO-1 | a", ["mcp__qase__qase_case_create"])

    monkeypatch.setattr(agent, "run_cli", fake_run_cli)
    monkeypatch.delenv("R2T_MCP_CONFIG", raising=False)
    monkeypatch.setenv("R2T_QASE_MCP_URL", "https://qase.example/mcp")
    QaseMcpManagement("DEMO").runner("p")
    assert "--strict-mcp-config" in seen["argv"] and list(json.loads(seen["config"])["mcpServers"]) == ["qase"]


@pytest.mark.parametrize("tool", ["mcp__claude_ai_Atlassian_Rovo__createJiraIssue", "mcp__my_server__create_case"])
def test_server_names_with_underscores_are_accepted_for_create_tools(tool):
    from qa_agent_pipeline.connectors.agent import validate_tools

    assert validate_tools(tool) == tool


@pytest.mark.parametrize("tool", ["mcp__a_b__deleteIssue", "mcp__a__b__createX", "mcp__a__createX*", "Read", "mcp__*"])
def test_other_tools_are_still_refused(tool):
    from qa_agent_pipeline.connectors.agent import validate_tools

    with pytest.raises(ConfigError):
        validate_tools(tool)


@pytest.mark.parametrize("tool", ["qase_case_create", "qase_suite_create"])
def test_qase_create_tools_are_accepted_by_name(tool):
    from qa_agent_pipeline.connectors.agent import validate_tools

    assert validate_tools(f"mcp__qase__{tool}") == f"mcp__qase__{tool}"


@pytest.mark.parametrize("tool", ["qase_case_delete", "qase_case_update", "qase_project_create", "qase_case_create_x", "qase_project_access_grant", "qase_*"])
def test_other_qase_tools_are_refused(tool):
    from qa_agent_pipeline.connectors.agent import validate_tools

    with pytest.raises(ConfigError):
        validate_tools(f"mcp__qase__{tool}")


def test_qase_uses_the_hosted_server_unless_a_url_is_set(monkeypatch):
    from qa_agent_pipeline.connectors.agent import validate_tools
    from qa_agent_pipeline.connectors.qase_mcp import DEFAULT_TOOLS, mcp_server

    monkeypatch.delenv("R2T_QASE_MCP_URL", raising=False)
    assert mcp_server() == ("qase", "https://mcp.qase.io/mcp") and validate_tools(DEFAULT_TOOLS)
    monkeypatch.setenv("R2T_QASE_MCP_URL", "https://qase.example/mcp")
    assert mcp_server() == ("qase", "https://qase.example/mcp")


def run_agent(monkeypatch, *outputs):
    """Run the publishing agent on prepared event streams; returns (answer or error, number of CLI calls)."""
    import qa_agent_pipeline.connectors.agent as agent
    from qa_agent_pipeline.providers.base import ProviderError

    calls = []
    monkeypatch.setattr(agent, "run_cli", lambda *a, **k: calls.append(1) or outputs[min(len(calls), len(outputs)) - 1])
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    try:
        return agent.claude_runner("R2T_NONE", TOOL, mcp_server=("atlassian", "https://x.example/mcp"))("p"), len(calls)
    except ProviderError as exc:
        return exc, len(calls)


TOOL = "mcp__atlassian__createJiraIssue"


def test_a_call_without_loaded_tools_is_repeated(monkeypatch):
    assert run_agent(monkeypatch, stream("no tool here"), stream("PROJ-1 | a", [TOOL], [TOOL])) == ("PROJ-1 | a", 2)


def test_repeats_are_limited_and_end_in_a_clear_error(monkeypatch):
    error, calls = run_agent(monkeypatch, stream("no tool here"))
    assert calls == 3 and "nothing was created" in str(error)


@pytest.mark.parametrize("output", [stream("FAILED | a | no Jira tool", [TOOL]), stream("FAILED | a | dropped", [], [TOOL])])
def test_a_call_that_could_have_created_something_is_never_repeated(monkeypatch, output):
    answer, calls = run_agent(monkeypatch, output)
    assert calls == 1 and answer.startswith("FAILED")


def test_an_unreadable_stream_is_an_error_not_a_repeat(monkeypatch):
    error, calls = run_agent(monkeypatch, "PROJ-1 | a")
    assert calls == 1 and "check the remote project" in str(error)


def test_qase_prompt_names_the_only_tools_the_agent_may_call(monkeypatch):
    from qa_agent_pipeline.connectors.qase_mcp import QaseMcpManagement

    model = "## Test cases\n### TC-1: a\n- Steps:\n  1. s\n- Expected: e\n- Covers: R-1\n"
    monkeypatch.setenv("R2T_QASE_MCP_TOOLS", "mcp__qase__qase_case_create")
    qase = QaseMcpManagement("DEMO")
    qase.publish(model)
    assert "only these tools: mcp__qase__qase_case_create." in qase.last_prompt and "one call per case" in qase.last_prompt


def test_storage_to_text_keeps_what_the_reader_of_the_page_sees():
    page = (
        '<p><ac:emoticon ac:name="tick" ac:emoji-fallback="✅" /> Done by <time datetime="2027-01-15" /></p>'
        '<p><ac:emoticon ac:name="cross" /> <del>Limit 10</del> Limit 20, 10<sup>6</sup> rows</p>'
        '<p>See <ac:link><ri:page ri:content-title="Refund rules" /></ac:link> and '
        '<ac:link><ri:page ri:content-title="Hidden title" /><ac:link-body>the price list</ac:link-body></ac:link>, '
        '<ac:link><ri:page ri:content-title="Other" /><ac:plain-text-link-body><![CDATA[limits]]></ac:plain-text-link-body></ac:link></p>'
    )
    text = storage_to_text(page)
    assert "✅ Done by 2027-01-15" in text and "(cross) ~~Limit 10~~ Limit 20, 10^6 rows" in text
    assert "See Refund rules and the price list, limits" in text and "Hidden title" not in text
