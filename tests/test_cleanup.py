"""`qa-agent-pipeline cleanup` deletes exactly what a run created, and nothing without --apply."""
import json

import pytest

import qa_agent_pipeline.cleanup as cleanup_mod
from qa_agent_pipeline.cleanup import cleanup_run
from qa_agent_pipeline.cli import main
from qa_agent_pipeline.connectors.errors import ApiError, ConfigError
from qa_agent_pipeline.connectors.jira import JiraTracker
from qa_agent_pipeline.connectors.qase import QaseManagement


class Server:
    """Fake REST service: path -> GET body; a missing path answers 404."""

    def __init__(self, items, access=True):
        self.items, self.deleted, self.access = items, [], access

    def __call__(self, method, url, headers, body):
        path = url.split("example.com")[1].split("?")[0]
        if self.access and path in ("/rest/api/3/project/PROJ", "/v1/project/DEMO"):
            return 200, b"{}"
        if path not in self.items:
            return 404, b"{}"
        if method == "DELETE":
            self.deleted.append(path)
            return 204, b""
        assert method == "GET"
        return 200, json.dumps(self.items[path]).encode()


def issue(key, labels=("qa-agent-pipeline",)):
    return {f"/rest/api/3/issue/{key}": {"key": key, "fields": {"labels": list(labels)}}}


def tracker(server):
    return JiraTracker("https://x.example.com", "a@example.com", "t", "PROJ", dry_run=False, transport=server)


def qase(server):
    return QaseManagement("t", "DEMO", base_url="https://api.example.com", dry_run=False, transport=server)


def run_with(tmp_path, **receipt):
    (tmp_path / "published.json").write_text(json.dumps(receipt))
    return tmp_path


def use(monkeypatch, name, made):
    monkeypatch.setattr(getattr(cleanup_mod, name), "from_env", classmethod(lambda cls, dry_run=True: made))


def test_without_apply_nothing_is_deleted_and_no_settings_are_needed(tmp_path, capsys):
    run = run_with(tmp_path, jira={"items": ["PROJ-1"]}, qase={"items": ["DEMO-1"]})
    before = (run / "published.json").read_text()
    assert main(["cleanup", str(run)]) == 0
    out = capsys.readouterr().out
    assert "PROJ-1" in out and "DEMO-1" in out and "nothing was deleted" in out
    assert (run / "published.json").read_text() == before


def test_only_created_keys_are_deleted_including_earlier_publishes(tmp_path, monkeypatch):
    run = run_with(tmp_path, jira={"items": ["(exists) PROJ-9", "PROJ-3"], "history": [{"items": ["PROJ-1"]}]})
    server = Server(issue("PROJ-1") | issue("PROJ-3") | issue("PROJ-9"))
    use(monkeypatch, "JiraTracker", tracker(server))
    assert cleanup_run(run, ("jira",), apply=True) == {"jira": ["PROJ-1", "PROJ-3"]}
    assert [p.rsplit("/", 1)[1] for p in server.deleted] == ["PROJ-1", "PROJ-3"]
    assert cleanup_run(run, ("jira",), apply=True) == {}


def test_an_unmarked_issue_stops_the_cleanup_and_a_repeat_continues(tmp_path, monkeypatch):
    run = run_with(tmp_path, jira={"items": ["PROJ-1", "PROJ-2"]})
    server = Server(issue("PROJ-1") | issue("PROJ-2", ["other"]))
    use(monkeypatch, "JiraTracker", tracker(server))
    with pytest.raises(ApiError, match="PROJ-2 no longer looks like"):
        cleanup_run(run, ("jira",), apply=True)
    assert json.loads((run / "published.json").read_text())["cleanup"]["jira"]["deleted"] == ["PROJ-1"]
    assert cleanup_run(run, ("jira",)) == {"jira": ["PROJ-2"]}


def test_a_moved_issue_is_not_deleted():
    server = Server({"/rest/api/3/issue/PROJ-1": {"key": "OTHER-5", "fields": {"labels": ["qa-agent-pipeline"]}}})
    with pytest.raises(ApiError):
        tracker(server).delete_issues(["PROJ-1"], lambda key: None)
    assert server.deleted == []


def test_an_item_that_is_already_gone_counts_as_deleted():
    done = []
    tracker(Server({})).delete_issues(["PROJ-1"], done.append)
    qase(Server({})).delete_cases(["DEMO-1"], done.append)
    assert done == ["PROJ-1", "DEMO-1"]


def test_qase_rest_checks_the_tag():
    server = Server({
        "/v1/case/DEMO/1": {"result": {"id": 1, "tags": [{"title": "qa-agent-pipeline"}]}},
        "/v1/case/DEMO/2": {"result": {"id": 2, "tags": []}},
    })
    with pytest.raises(ApiError, match="DEMO-2"):
        qase(server).delete_cases(["DEMO-1", "DEMO-2"], lambda key: None)
    assert server.deleted == ["/v1/case/DEMO/1"]


def test_a_key_of_another_project_is_refused_before_any_deletion(tmp_path, monkeypatch):
    run = run_with(tmp_path, jira={"items": ["PROJ-1"]}, qase={"items": ["OTHER-1"]})
    server = Server(issue("PROJ-1"))
    use(monkeypatch, "JiraTracker", tracker(server))
    use(monkeypatch, "QaseManagement", qase(server))
    with pytest.raises(ConfigError, match="OTHER-1"):
        cleanup_run(run, ("jira", "qase"), apply=True)
    assert server.deleted == []


def test_a_qase_plan_without_the_api_names_the_cases_to_delete_by_hand(tmp_path, monkeypatch):
    run = run_with(tmp_path, qase={"items": ["DEMO-1", "DEMO-2"]})
    use(monkeypatch, "QaseManagement", qase(lambda *request: (403, b"{}")))
    with pytest.raises(ConfigError, match="suite of this run .* by hand in Qase: DEMO-1, DEMO-2"):
        cleanup_run(run, ("qase",), apply=True)
    assert cleanup_run(run, ("qase",)) == {"qase": ["DEMO-1", "DEMO-2"]}


def test_a_run_that_published_nothing_is_an_error(tmp_path, capsys):
    assert main(["cleanup", str(tmp_path)]) == 1
    assert "no published.json" in capsys.readouterr().err


def test_a_project_without_access_is_not_taken_for_deleted_items(tmp_path, monkeypatch):
    run = run_with(tmp_path, jira={"items": ["PROJ-1"]}, qase={"items": ["DEMO-1"]})
    before = (run / "published.json").read_text()
    use(monkeypatch, "JiraTracker", tracker(Server({}, access=False)))
    use(monkeypatch, "QaseManagement", qase(Server({}, access=False)))
    for target in ("jira", "qase"):
        with pytest.raises(ConfigError, match="not visible"):
            cleanup_run(run, (target,), apply=True)
    assert (run / "published.json").read_text() == before


def test_an_unfinished_publish_is_named_even_when_no_key_is_known(tmp_path, capsys):
    run = run_with(tmp_path, jira={"items": [], "complete": False, "mode": "mcp"}, qase={"items": ["DEMO-1"], "complete": True})
    cleanup_run(run, ("qase",))
    assert capsys.readouterr().err == ""
    assert main(["cleanup", str(run)]) == 0
    err = capsys.readouterr().err
    assert "jira" in err and "did not finish" in err and "qase" not in err


def test_the_advice_names_the_suite_from_the_receipt_and_never_offers_to_delete_a_shared_one(tmp_path, monkeypatch):
    run = run_with(tmp_path, qase={"items": ["DEMO-1"], "suite": "Login tests"})
    use(monkeypatch, "QaseManagement", qase(lambda *request: (403, b"{}")))
    with pytest.raises(ConfigError, match="these cases by hand in Qase: DEMO-1") as error:
        cleanup_run(run, ("qase",), apply=True)
    assert "`Login tests`" in str(error.value) and "Delete the suite" not in str(error.value) and run.name not in str(error.value)
