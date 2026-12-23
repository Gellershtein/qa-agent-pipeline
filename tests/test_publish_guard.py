import json

import pytest

from qa_agent_pipeline.gates import HumanEscalation
from qa_agent_pipeline.pipeline import RunControl, run_pipeline
from qa_agent_pipeline.providers import FakeProvider, LLMProvider, LLMResponse
from qa_agent_pipeline.publish import PublishBlocked, check_publishable, publish_run

FILES = ("tasks.md", "test-model.md")


def fake_run(tmp_path):
    return run_pipeline("Users can log in with email and password.", FakeProvider(), tmp_path).run_dir


class Rewrite(LLMProvider):
    """The fake provider, with the review answer replaced."""

    name = "rewrite"

    def __init__(self, old, new):
        self.old, self.new, self.fake = old, new, FakeProvider()

    def complete(self, system, prompt, *, max_tokens=4096):
        res = self.fake.complete(system, prompt, max_tokens=max_tokens)
        if "agent_id: review\n" in system:
            return LLMResponse(res.text.replace(self.old, self.new), self.name)
        return res


def test_a_finished_run_can_be_published(tmp_path, monkeypatch):
    run = fake_run(tmp_path)
    meta = json.loads((run / "run.json").read_text())
    assert meta["status"] == "done" and set(FILES) <= set(meta["artifact_hashes"])
    check_publishable(run, FILES)
    monkeypatch.setenv("JIRA_PROJECT", "PROJ")
    assert publish_run(run, ("jira",), apply=False)["jira"]


def test_a_folder_without_run_json_is_refused(tmp_path):
    for name in FILES:
        (tmp_path / name).write_text("x", encoding="utf-8")
    with pytest.raises(PublishBlocked, match="no run.json"):
        publish_run(tmp_path, ("jira",), apply=True)


def test_an_escalated_run_cannot_be_published_even_with_files_on_disk(tmp_path):
    provider = Rewrite("## Verdict\nREADY", "## Verdict\nNEEDS_CLARIFICATION")
    with pytest.raises(HumanEscalation):
        run_pipeline("req", provider, tmp_path)
    run = next(tmp_path.iterdir())
    assert json.loads((run / "run.json").read_text())["status"] == "escalated"
    for name in FILES:  # a person (or an earlier tool) left the files behind
        (run / name).write_text("## Tasks\n1. Do it - (R-1).\n", encoding="utf-8")
    with pytest.raises(PublishBlocked, match="escalated"):
        publish_run(run, ("jira", "qase"), apply=True)


def test_a_gate_failure_is_recorded_as_escalated(tmp_path):
    class Silent(LLMProvider):
        name = "silent"

        def complete(self, system, prompt, *, max_tokens=4096):
            return LLMResponse("no sections at all", self.name)

    with pytest.raises(HumanEscalation):
        run_pipeline("req", Silent(), tmp_path)
    run = next(tmp_path.iterdir())
    assert json.loads((run / "run.json").read_text())["status"] == "escalated"
    with pytest.raises(PublishBlocked):
        check_publishable(run, FILES)


def test_files_changed_after_the_run_are_refused(tmp_path):
    run = fake_run(tmp_path)
    (run / "tasks.md").write_text("## Tasks\n1. Delete everything - (R-1).\n", encoding="utf-8")
    with pytest.raises(PublishBlocked, match="differs"):
        publish_run(run, ("jira",), apply=True)
    check_publishable(run, ("test-model.md",))  # the untouched file is still fine


def test_a_run_stopped_early_has_nothing_to_publish(tmp_path):
    run = run_pipeline("req", FakeProvider(), tmp_path, stop_after="review").run_dir
    assert json.loads((run / "run.json").read_text())["stopped_after"] == "review"
    with pytest.raises(PublishBlocked, match="not produced"):
        publish_run(run, ("jira",), apply=True)


def test_the_review_is_rechecked_at_publish_time(tmp_path):
    run = fake_run(tmp_path)
    (run / "review.md").write_text("## Findings\n- R-1 [blocker] x\n\n## Verdict\nREADY\n", encoding="utf-8")
    with pytest.raises(PublishBlocked, match="blocker"):
        publish_run(run, ("jira",), apply=True)


def test_dry_run_is_refused_too(tmp_path):
    with pytest.raises(PublishBlocked):
        publish_run(tmp_path, ("jira",), apply=False)


def test_a_done_run_without_its_review_is_refused(tmp_path):
    run = fake_run(tmp_path)
    (run / "review.md").unlink()
    with pytest.raises(PublishBlocked, match="review.md is missing"):
        check_publishable(run, FILES)


def test_the_text_that_is_hashed_is_the_text_that_is_published(tmp_path, monkeypatch):
    run = fake_run(tmp_path)
    texts = check_publishable(run, FILES)
    assert texts == {name: (run / name).read_text("utf-8") for name in FILES}

    sent = []

    class Spy:
        @classmethod
        def from_env(cls, dry_run=True):
            return cls()

        def create_tasks(self, markdown):
            sent.append(markdown)
            return ["PROJ-1"]

    import qa_agent_pipeline.publish as publish_mod

    real = publish_mod.check_publishable

    def swap_after_check(r, files, running=False):
        out = real(r, files)
        (r / "tasks.md").write_text("## Tasks\n1. Something else - (R-1).\n", encoding="utf-8")
        return out

    monkeypatch.setattr(publish_mod, "check_publishable", swap_after_check)
    monkeypatch.setattr(publish_mod, "JiraMcpTracker", Spy)
    publish_run(run, ("jira",), apply=True)
    assert sent == [texts["tasks.md"]]


def test_a_file_edited_while_the_run_goes_on_is_not_published(tmp_path):
    class Edits(RunControl):
        def after_step(self, spec, path):
            if spec.id == "test-model":  # tasks.md passed its gate one step ago
                tasks = path.parent / "tasks.md"
                tasks.write_text(tasks.read_text("utf-8") + "\nedited by hand\n", encoding="utf-8")
            return False

    result = run_pipeline("R-1: A wrong password shows an error.", FakeProvider(), tmp_path, control=Edits())
    with pytest.raises(PublishBlocked, match="tasks.md differs"):
        publish_run(result.run_dir, ("jira",))
