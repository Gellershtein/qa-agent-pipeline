import json

import pytest

import qa_agent_pipeline.publish as publish_mod
from qa_agent_pipeline.cli import main
from qa_agent_pipeline.connectors.errors import PartialFailure
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider, LLMResponse
from qa_agent_pipeline.publish import PublishBlocked, publish_run


class StubJira:
    calls = []

    def __init__(self, dry_run):
        self.dry_run = dry_run

    @classmethod
    def from_env(cls, dry_run=True):
        return cls(dry_run)

    def create_tasks(self, markdown):
        StubJira.calls.append(self.dry_run)
        return ["(dry-run) a"] if self.dry_run else ["PROJ-1", "PROJ-2"]


class StubQase:
    fail = False
    last = None

    def __init__(self, dry_run):
        self.dry_run, self.suite_title = dry_run, None
        StubQase.last = self

    @classmethod
    def from_env(cls, dry_run=True):
        return cls(dry_run)

    def publish(self, markdown):
        if StubQase.fail:
            raise PartialFailure("Qase stopped at TC-2", ["DEMO-1"], "TC-2")
        return ["(dry-run) TC-1"] if self.dry_run else ["DEMO-1", "DEMO-2"]


@pytest.fixture(autouse=True)
def stubs(monkeypatch):
    StubJira.calls, StubQase.fail, StubQase.last = [], False, None
    monkeypatch.setattr(publish_mod, "JiraTracker", StubJira)
    monkeypatch.setattr(publish_mod, "QaseManagement", StubQase)


def finished_run(tmp_path):
    return run_pipeline("Users can log in with email and password.", FakeProvider(), tmp_path).run_dir


def test_a_dry_run_lists_jira_then_qase_and_writes_no_receipt(tmp_path):
    run = finished_run(tmp_path)
    out = publish_run(run, ("qase", "jira"), jira_mode="rest", qase_mode="rest")
    assert list(out) == ["jira", "qase"]
    assert not (run / "published.json").exists()


def test_apply_writes_the_receipt_and_refuses_a_second_publish(tmp_path):
    run = finished_run(tmp_path)
    publish_run(run, ("jira", "qase"), apply=True, jira_mode="rest", qase_mode="rest")
    receipt = json.loads((run / "published.json").read_text())
    assert receipt["jira"]["items"] == ["PROJ-1", "PROJ-2"] and receipt["qase"]["complete"] is True
    with pytest.raises(PublishBlocked, match="already published"):
        publish_run(run, ("jira",), apply=True, jira_mode="rest")
    assert publish_run(run, ("jira",), apply=True, jira_mode="rest", again=True)["jira"] == ["PROJ-1", "PROJ-2"]


def test_a_partial_failure_is_recorded_and_the_earlier_target_is_kept(tmp_path):
    run = finished_run(tmp_path)
    StubQase.fail = True
    with pytest.raises(PartialFailure):
        publish_run(run, ("jira", "qase"), apply=True, jira_mode="rest", qase_mode="rest")
    receipt = json.loads((run / "published.json").read_text())
    assert receipt["jira"]["complete"] is True
    assert receipt["qase"] == {**receipt["qase"], "items": ["DEMO-1"], "complete": False}
    StubQase.fail = False  # the finished Jira part is not repeated, the unfinished Qase part can be
    assert publish_run(run, ("qase",), apply=True, qase_mode="rest")["qase"] == ["DEMO-1", "DEMO-2"]


def test_qase_cases_go_into_a_suite_named_after_the_run(tmp_path):
    run = finished_run(tmp_path)
    publish_run(run, ("qase",), qase_mode="rest")
    assert StubQase.last.suite_title == f"qa-agent-pipeline {run.name}"


def cli(*args):
    return main(["run", *args])


def test_run_with_publish_is_a_dry_run_by_default(tmp_path, capsys):
    req = tmp_path / "r.md"
    req.write_text("Users can log in.", encoding="utf-8")
    code = cli(str(req), "--provider", "fake", "--out", str(tmp_path / "runs"), "--publish", "--jira-mode", "rest", "--qase-mode", "rest")
    out = capsys.readouterr().out
    assert code == 0 and out.index("jira:") < out.index("qase:") and "Dry run: nothing was sent" in out
    assert StubJira.calls == [True]


def test_run_with_publish_apply_creates_and_reports(tmp_path, capsys):
    req = tmp_path / "r.md"
    req.write_text("Users can log in.", encoding="utf-8")
    code = cli(str(req), "--provider", "fake", "--out", str(tmp_path / "runs"), "--publish", "jira", "--apply", "--jira-mode", "rest")
    assert code == 0 and "PROJ-1" in capsys.readouterr().out and StubJira.calls == [False]


def test_a_blocked_review_stops_before_any_publishing(tmp_path, monkeypatch, capsys):
    class Blocking(FakeProvider):
        def complete(self, system, prompt, *, max_tokens=4096):
            res = super().complete(system, prompt, max_tokens=max_tokens)
            if "agent_id: review\n" in system:
                return LLMResponse(res.text.replace("READY", "NEEDS_CLARIFICATION").replace("[major]", "[blocker]"), "fake")
            return res

    monkeypatch.setattr("qa_agent_pipeline.cli.get_provider", lambda name=None: Blocking())
    req = tmp_path / "r.md"
    req.write_text("Users can log in.", encoding="utf-8")
    code = cli(str(req), "--out", str(tmp_path / "runs"), "--publish", "--apply")
    assert code == 2 and StubJira.calls == [] and "Stopped for a human decision" in capsys.readouterr().err


def test_apply_without_publish_is_an_error(tmp_path, capsys):
    req = tmp_path / "r.md"
    req.write_text("x", encoding="utf-8")
    assert cli(str(req), "--provider", "fake", "--out", str(tmp_path), "--apply") == 1
    assert "--apply needs --publish" in capsys.readouterr().err


def test_a_publish_failure_tells_what_was_already_created(tmp_path, capsys):
    run = finished_run(tmp_path)
    StubQase.fail = True
    code = main(["publish", str(run), "--apply", "--jira-mode", "rest", "--qase-mode", "rest"])
    err = capsys.readouterr().err
    assert code == 1 and "DEMO-1" in err and "published.json" in err


def test_the_mcp_agent_is_told_to_put_the_cases_into_a_suite_named_after_the_run(tmp_path, monkeypatch):
    monkeypatch.setenv("QASE_PROJECT", "DEMO")
    monkeypatch.delenv("QASE_SUITE_TITLE", raising=False)
    prompts = []

    def runner(prompt):
        prompts.append(prompt)
        return "DEMO-1 | TC-1\nDEMO-2 | TC-2"

    monkeypatch.setattr(publish_mod.QaseMcpManagement, "from_env", classmethod(
        lambda cls, dry_run=True: cls("DEMO", runner, dry_run)))
    run = finished_run(tmp_path)
    assert publish_run(run, ("qase",), apply=True) == {"qase": ["DEMO-1", "DEMO-2"]}
    assert f"one suite named exactly `qa-agent-pipeline {run.name}`" in prompts[0]


def test_the_suite_name_can_be_set_for_the_mcp_mode(monkeypatch):
    monkeypatch.setenv("QASE_PROJECT", "DEMO")
    monkeypatch.setenv("QASE_SUITE_TITLE", "Sign-in")
    assert publish_mod.QaseMcpManagement.from_env(runner=lambda prompt: "").suite_title == "Sign-in"


def test_a_repeat_skips_the_finished_target_and_publishes_the_other(tmp_path):
    run = finished_run(tmp_path)
    publish_run(run, ("jira",), apply=True, jira_mode="rest")
    StubJira.calls.clear()
    assert publish_run(run, ("jira", "qase"), apply=True, jira_mode="rest", qase_mode="rest") == {"qase": ["DEMO-1", "DEMO-2"]}
    assert StubJira.calls == []


def test_the_advice_after_a_half_finished_agent_write_names_only_that_target(tmp_path):
    run = finished_run(tmp_path)
    publish_run(run, ("jira",), apply=True, jira_mode="rest")
    receipt = json.loads((run / "published.json").read_text())
    receipt["qase"] = {"items": [], "complete": False, "mode": "mcp"}
    (run / "published.json").write_text(json.dumps(receipt))
    with pytest.raises(PublishBlocked, match="--to qase --again"):
        publish_run(run, ("jira", "qase"), apply=True, jira_mode="rest")
