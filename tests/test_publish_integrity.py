import json
import urllib.request

import pytest

import qa_agent_pipeline.publish as publish_mod
from qa_agent_pipeline.connectors import ApiError, ConfigError, JiraMcpTracker, JiraTracker, QaseManagement, QaseMcpManagement
from qa_agent_pipeline.connectors.errors import PartialFailure
from qa_agent_pipeline.connectors.http import _RefuseRedirects, require_https
from qa_agent_pipeline.connectors.parse import parse_test_cases
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.providers.openai_compat import OpenAICompatProvider
from qa_agent_pipeline.publish import PublishBlocked, publish_run

TASKS = "## Tasks\n1. Clarify lockout - ask (R-1)\n2. Specify error text - write (R-2)\n3. Add retry - code (R-3)\n"
CASES = (
    "## Test cases\n### TC-1: Valid login\n- Preconditions: user exists\n- Steps:\n  1. Open page\n  2. Submit\n"
    "- Expected: dashboard opens\n- Covers: R-1\n"
)


class Script:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, json.loads(body) if body else None))
        status, payload = self.answers.pop(0)
        return status, json.dumps(payload).encode()


def listing(*entities):
    return 200, {"result": {"entities": list(entities), "total": len(entities), "filtered": len(entities)}}


def qase(t, **kw):
    return QaseManagement("tok", "DEMO", dry_run=False, transport=t, **kw)


def jira(t):
    return JiraTracker("https://x.atlassian.net", "e@example.com", "tok", "PROJ", dry_run=False, transport=t)


# --- Qase dedupe -----------------------------------------------------------------------------------

def test_a_case_with_the_same_id_but_another_title_is_not_the_same_case():
    t = Script(listing({"id": 7, "title": "TC-1: old"}), (200, {"result": {"id": 9}}))
    assert qase(t).publish(CASES) == ["DEMO-9"]


def test_a_case_with_the_same_title_but_other_steps_is_not_the_same_case():
    other = {"id": 7, "title": "TC-1: Valid login", "steps": [{"action": "Something else"}]}
    t = Script(listing(other), (200, {"result": {"id": 9}}))
    assert qase(t).publish(CASES) == ["DEMO-9"]
    same = {"id": 7, "title": "TC-1: Valid login", "steps": [{"action": "Open page"}, {"action": "Submit"}]}
    assert qase(Script(listing(same))).publish(CASES) == ["(exists) DEMO-7"]


def test_with_a_suite_the_lookup_is_limited_to_that_suite():
    t = Script(listing(), (200, {"result": {"id": 3}}), listing(), (200, {"result": {"id": 9}}))
    qase(t, suite_title="qa-agent-pipeline run-2").publish(CASES)
    case_lookup = t.calls[2][1]
    assert "/v1/case/DEMO" in case_lookup and "suite_id=3" in case_lookup


# --- REST answers of the wrong shape -----------------------------------------------------------------

def test_qase_answer_without_a_result_is_a_partial_failure_not_a_key_error():
    t = Script(listing(), (200, {"status": True}))
    with pytest.raises(PartialFailure) as exc:
        qase(t).publish(CASES)
    assert exc.value.failed_at == "TC-1" and exc.value.created == []


def test_jira_answer_without_a_key_keeps_what_was_created_before():
    t = Script((200, {"issues": [], "isLast": True}), (201, {"key": "PROJ-1"}),
               (200, {"issues": [], "isLast": True}), (201, {}))
    with pytest.raises(PartialFailure) as exc:
        jira(t).create_tasks(TASKS)
    assert exc.value.created == ["PROJ-1"] and exc.value.failed_at.startswith("Specify")


# --- MCP answers ---------------------------------------------------------------------------------------

def mcp_jira(answer):
    return JiraMcpTracker("PROJ", runner=lambda _p: answer, dry_run=False)


def test_mcp_partial_answer_keeps_the_created_keys():
    with pytest.raises(PartialFailure) as exc:
        mcp_jira("PROJ-1 | Clarify lockout\nPROJ-2 | Specify error text\nFAILED | Add retry | boom").create_tasks(TASKS)
    assert exc.value.created == ["PROJ-1", "PROJ-2"] and exc.value.failed_at == "Add retry"


@pytest.mark.parametrize(
    "answer",
    ["OTHER-1 | A\nX-2 | B\nZ-3 | C", "PROJ-1 | A\nPROJ-1 | B\nPROJ-1 | C", "PROJ-1 | A\nPROJ-2 | B", "PROJ-1 | A\nPROJ-2 | B\nPROJ-3 | C\nPROJ-4 | D"],
)
def test_mcp_keys_are_validated(answer):
    with pytest.raises(ApiError):
        mcp_jira(answer).create_tasks(TASKS)


def test_mcp_foreign_keys_alone_are_not_recorded_as_created():
    with pytest.raises(ApiError) as exc:
        mcp_jira("OTHER-1 | A\nX-2 | B\nZ-3 | C").create_tasks(TASKS)
    assert not isinstance(exc.value, PartialFailure)


def test_qase_mcp_checks_the_project_prefix():
    with pytest.raises(ApiError):
        QaseMcpManagement("DEMO", runner=lambda _p: "PROJ-1 | TC-1", dry_run=False).publish(CASES)
    assert QaseMcpManagement("DEMO", runner=lambda _p: "DEMO-1 | TC-1", dry_run=False).publish(CASES) == ["DEMO-1"]


# --- publish_run -----------------------------------------------------------------------------------------

class StubJira:
    writes = 0

    @classmethod
    def from_env(cls, dry_run=True):
        return cls()

    def create_tasks(self, markdown):
        StubJira.writes += 1
        return ["PROJ-1"]


class StubQase:
    mode = "ok"

    @classmethod
    def from_env(cls, dry_run=True):
        if StubQase.mode == "config":
            raise ConfigError("set QASE_PROJECT")
        return cls()

    suite_title = None

    def publish(self, markdown):
        if StubQase.mode == "partial":
            raise PartialFailure("stopped", ["DEMO-1"], "TC-2", existing=["DEMO-5"])
        return ["DEMO-1"]


@pytest.fixture
def stubs(monkeypatch):
    StubJira.writes, StubQase.mode = 0, "ok"
    monkeypatch.setattr(publish_mod, "JiraTracker", StubJira)
    monkeypatch.setattr(publish_mod, "QaseManagement", StubQase)


def finished_run(tmp_path):
    return run_pipeline("Users can log in with email and password.", FakeProvider(), tmp_path).run_dir


def test_settings_of_every_target_are_checked_before_the_first_write(tmp_path, stubs):
    run = finished_run(tmp_path)
    StubQase.mode = "config"
    with pytest.raises(ConfigError):
        publish_run(run, ("jira", "qase"), apply=True, jira_mode="rest", qase_mode="rest")
    assert StubJira.writes == 0 and not (run / "published.json").exists()


def test_the_receipt_keeps_earlier_entries_in_history(tmp_path, stubs):
    run = finished_run(tmp_path)
    StubQase.mode = "partial"
    with pytest.raises(PartialFailure):
        publish_run(run, ("qase",), apply=True, qase_mode="rest")
    first = json.loads((run / "published.json").read_text())["qase"]
    assert first["complete"] is False and first["existing"] == ["DEMO-5"] and "history" not in first
    StubQase.mode = "ok"
    publish_run(run, ("qase",), apply=True, qase_mode="rest")
    second = json.loads((run / "published.json").read_text())["qase"]
    assert second["complete"] is True and len(second["history"]) == 1 and second["history"][0]["items"] == ["DEMO-1"]
    publish_run(run, ("qase",), apply=True, qase_mode="rest", again=True)
    third = json.loads((run / "published.json").read_text())["qase"]
    assert [h["complete"] for h in third["history"]] == [False, True]


def test_an_unfinished_mcp_target_is_not_repeated_without_again(tmp_path, stubs, monkeypatch):
    run = finished_run(tmp_path)
    StubQase.mode = "partial"
    with pytest.raises(PartialFailure):
        publish_run(run, ("qase",), apply=True, qase_mode="rest")
    monkeypatch.setattr(publish_mod, "QaseMcpManagement", StubQase)
    receipt = json.loads((run / "published.json").read_text())
    receipt["qase"]["mode"] = "mcp"
    (run / "published.json").write_text(json.dumps(receipt))
    with pytest.raises(PublishBlocked, match="DEMO-1"):
        publish_run(run, ("qase",), apply=True, qase_mode="mcp")
    StubQase.mode = "ok"
    assert publish_run(run, ("qase",), apply=True, qase_mode="mcp", again=True)["qase"] == ["DEMO-1"]


# --- transport and URLs ----------------------------------------------------------------------------------

def test_redirects_are_refused_and_name_only_the_target_host():
    req = urllib.request.Request("https://x.atlassian.net/rest", headers={"Authorization": "Basic secret123"})
    with pytest.raises(ApiError) as exc:
        _RefuseRedirects().redirect_request(req, None, 302, "Found", {}, "https://evil.example.org/path?token=abc")
    assert "evil.example.org" in str(exc.value) and "token=abc" not in str(exc.value) and "secret123" not in str(exc.value)


@pytest.mark.parametrize("url", ["http://x.atlassian.net", "file:///etc/passwd", "ftp://x.example.com", "x.atlassian.net"])
def test_base_urls_need_https(url):
    with pytest.raises(ConfigError):
        require_https(url, "the base URL")
    with pytest.raises(ConfigError):
        JiraTracker(url, "e", "t", "PROJ")
    with pytest.raises(ConfigError):
        QaseManagement("t", "DEMO", base_url=url)


def test_loopback_http_is_allowed():
    assert require_https("http://localhost:8080/", "u") == "http://localhost:8080"
    assert require_https("https://x.atlassian.net/", "u") == "https://x.atlassian.net"


def test_openai_compatible_base_url_scheme():
    OpenAICompatProvider("http://localhost:11434/v1", "m")
    OpenAICompatProvider("https://api.example.com/v1", "m")
    for bad in ("file:///etc/passwd", "http://api.example.com/v1", ""):
        with pytest.raises(ValueError):
            OpenAICompatProvider(bad, "m")


# --- parsing ---------------------------------------------------------------------------------------------

def test_bullet_markers_are_stripped_from_steps():
    md = "## Test cases\n### TC-1: x\n- Steps:\n  - Open page\n  * Click\n  1) Submit\n  2. Done\n- Expected: ok\n"
    assert parse_test_cases(md)[0].steps == ("Open page", "Click", "Submit", "Done")


# --- REST: searches, equal titles, interruptions ------------------------------------------------------------

@pytest.mark.parametrize("answer", [{}, {"status": True, "result": {}}])
def test_a_search_answer_without_a_list_stops_the_write(answer):
    for write in (lambda t: jira(t).create_tasks(TASKS), lambda t: qase(t).publish(CASES),
                  lambda t: qase(t, suite_title="s").publish(CASES)):
        t = Script((200, answer), (200, {"key": "PROJ-1", "result": {"id": 1}}))
        with pytest.raises(PartialFailure, match="without a list"):
            write(t)
        assert [c[0] for c in t.calls] == ["GET"]


def test_two_tasks_with_the_same_title_are_two_issues():
    found = {"issues": [{"key": "PROJ-1", "fields": {"summary": "Fix text"}}], "isLast": True}
    t = Script((200, {"issues": [], "isLast": True}), (201, {"key": "PROJ-1"}), (200, found), (201, {"key": "PROJ-2"}))
    assert jira(t).create_tasks("## Tasks\n1. Fix text - login (R-1)\n2. Fix text - cart (R-1)\n") == ["PROJ-1", "PROJ-2"]


@pytest.mark.parametrize("target", ["jira", "qase"])
def test_an_interrupted_rest_write_keeps_what_it_created(tmp_path, monkeypatch, target):
    run = finished_run(tmp_path)
    posts = []

    def transport(method, url, headers, body):
        if method == "GET":
            return 200, json.dumps({"issues": [], "result": {"entities": [], "total": 0}}).encode()
        if "/suite/" in url:
            return 200, b'{"result": {"id": 3}}'
        posts.append(url)
        if len(posts) == 2:
            raise KeyboardInterrupt
        return 200, b'{"key": "PROJ-1", "result": {"id": 1}}'

    name, made = ("JiraTracker", jira(transport)) if target == "jira" else ("QaseManagement", qase(transport))
    monkeypatch.setattr(getattr(publish_mod, name), "from_env", classmethod(lambda cls, dry_run=True: made))
    with pytest.raises(KeyboardInterrupt):
        publish_run(run, (target,), apply=True, jira_mode="rest", qase_mode="rest")
    entry = json.loads((run / "published.json").read_text())[target]
    assert entry["items"] == [{"jira": "PROJ-1", "qase": "DEMO-1"}[target]] and entry["complete"] is False
    assert "history" not in entry
