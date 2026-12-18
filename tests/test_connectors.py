import json

import pytest

from req2test.agents import AGENTS
from req2test.connectors import ApiError, ConfigError, ConfluenceSource, JiraTracker, QaseManagement
from req2test.connectors.confluence import page_id_from, storage_to_text
from req2test.connectors.parse import parse_tasks, parse_test_cases
from req2test.gates import check_gate
from req2test.providers import FakeProvider
from req2test.publish import publish_run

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
    assert "R-2" in fields["labels"] and "req2test" in fields["labels"]


def test_jira_apply_creates_issues_and_returns_keys():
    t = Recorder((201, {"key": "PROJ-1"}), (201, {"key": "PROJ-2"}))
    jira = JiraTracker("https://x.atlassian.net", "me@x.com", "tok", "PROJ", dry_run=False, transport=t)
    assert jira.create_tasks(TASKS) == ["PROJ-1", "PROJ-2"]
    assert t.calls[0][0] == "POST" and t.calls[0][1].endswith("/rest/api/3/issue")


def test_qase_payload_puts_expected_on_last_step_and_tags_requirements():
    qase = QaseManagement("tok", "DEMO", dry_run=True)
    qase.publish(CASES)
    first = qase.payloads[0]
    assert first["title"] == "TC-1: Valid credentials open the dashboard"
    assert first["steps"][-1]["expected_result"] == "the dashboard opens" and first["steps"][0]["expected_result"] == ""
    assert "R-3" in first["tags"] and first["preconditions"] == "user exists and is active"


def test_qase_apply_uses_token_header_and_returns_ids():
    t = Recorder((200, {"status": True, "result": {"id": 7}}), (200, {"status": True, "result": {"id": 8}}))
    qase = QaseManagement("secret", "DEMO", dry_run=False, transport=t)
    assert qase.publish(CASES) == ["DEMO-7", "DEMO-8"]
    assert t.calls[0][2]["Token"] == "secret" and t.calls[0][1].endswith("/v1/case/DEMO")


def test_http_error_becomes_api_error():
    t = Recorder((401, {"message": "bad token"}))
    with pytest.raises(ApiError) as exc:
        ConfluenceSource("https://x.atlassian.net", "me@x.com", "tok", "42", t).load()
    assert exc.value.status == 401


def test_publish_run_is_dry_by_default(tmp_path, monkeypatch):
    (tmp_path / "tasks.md").write_text(TASKS, encoding="utf-8")
    (tmp_path / "test-model.md").write_text(CASES, encoding="utf-8")
    for k, v in {"JIRA_URL": "https://x", "JIRA_EMAIL": "e", "JIRA_API_TOKEN": "t", "JIRA_PROJECT": "PROJ",
                 "QASE_API_TOKEN": "t", "QASE_PROJECT": "DEMO"}.items():
        monkeypatch.setenv(k, v)
    out = publish_run(tmp_path, ("jira", "qase"), apply=False)
    assert all(v.startswith("(dry-run)") for v in out["jira"] + out["qase"]) and len(out["qase"]) == 2


def test_missing_env_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("JIRA_URL", raising=False)
    with pytest.raises(ConfigError, match="JIRA_URL"):
        JiraTracker.from_env()


def test_confluence_reuses_the_jira_site_and_token(monkeypatch):
    for k in ("CONFLUENCE_URL", "CONFLUENCE_EMAIL", "CONFLUENCE_API_TOKEN", "JIRA_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("JIRA_BASE_URL", "https://x.atlassian.net/wiki/")
    monkeypatch.setenv("JIRA_EMAIL", "me@x.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "tok")
    t = Recorder((200, {"title": "T", "body": {"storage": {"value": "<p>hi</p>"}}}))
    ConfluenceSource.from_env("42", t).load()
    assert t.calls[0][1].startswith("https://x.atlassian.net/wiki/api/v2/pages/42")
