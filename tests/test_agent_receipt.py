"""What an agent did is taken from the recorded tool calls, and an interrupted write always leaves a receipt."""
import json
import os

import pytest

import qa_agent_pipeline.connectors.agent as agent
import qa_agent_pipeline.publish as publish_mod
from qa_agent_pipeline.connectors import ApiError, JiraMcpTracker
from qa_agent_pipeline.connectors.errors import NothingCreated, PartialFailure
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.providers.base import NotStarted, ProviderError
from qa_agent_pipeline.publish import PublishBlocked, publish_run

CREATE = "mcp__atlassian__createJiraIssue"


def events(answer, *results, name=CREATE):
    """A CLI stream: one create call per result; a result is text, or an exception for a failed call. No answer: cut off."""
    out = [{"type": "system", "subtype": "init", "tools": [name]}]
    for n, result in enumerate(results):
        failed = isinstance(result, Exception)
        out.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{n}", "name": name}]}})
        out.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{n}", "is_error": failed, "content": [{"type": "text", "text": str(result)}]}]}})
    if answer is not None:
        out.append({"type": "result", "result": answer})
    return "\n".join(json.dumps(e) for e in out)


def report(monkeypatch, output, titles, project="PROJ"):
    monkeypatch.setattr(agent, "run_cli", lambda *a, **k: output)
    answer = agent.claude_runner("R2T_NONE", CREATE, mcp_server=("atlassian", "https://x.example/mcp"))("p")
    return agent.read_report(answer, project, titles, "issues")


def test_a_report_that_matches_the_calls_is_accepted(monkeypatch):
    assert report(monkeypatch, events("PROJ-1 | a\nPROJ-2 | b", '{"key": "PROJ-1"}', '{"key": "PROJ-2"}'), ["a", "b"]) == ["PROJ-1", "PROJ-2"]
    assert report(monkeypatch, events("DEMO-7 | a", '{"id": 7, "suite_id": 3}'), ["a"], "DEMO") == ["DEMO-7"]


def test_invented_keys_are_refused(monkeypatch):
    with pytest.raises(NothingCreated):
        report(monkeypatch, events("PROJ-1 | a\nPROJ-2 | b"), ["a", "b"])
    with pytest.raises(ApiError) as error:  # calls were made, all refused: not proven that nothing exists
        report(monkeypatch, events("PROJ-1 | a", RuntimeError("403")), ["a"])
    assert not isinstance(error.value, (NothingCreated, PartialFailure))
    with pytest.raises(PartialFailure) as error:
        report(monkeypatch, events("PROJ-1 | a\nPROJ-2 | b", '{"key": "PROJ-1"}', RuntimeError("403")), ["a", "b"])
    assert error.value.created == ["PROJ-1"]


def test_keys_that_the_answer_lost_come_from_the_calls(monkeypatch):
    with pytest.raises(PartialFailure) as error:
        report(monkeypatch, events("Both issues are ready.", '{"key": "PROJ-1"}', '{"key": "PROJ-2"}'), ["a", "b"])
    assert error.value.created == ["PROJ-1", "PROJ-2"]


@pytest.mark.parametrize("answer", ["`PROJ-1` | a", "- PROJ-1 | a", "1. **PROJ-1** | a", "| PROJ-1 | a |"])
def test_small_changes_of_the_format_are_read(answer):
    assert agent.read_report(answer, "PROJ", ["a"], "issues") == ["PROJ-1"]


@pytest.fixture
def finished(tmp_path, monkeypatch):
    """A finished run and a function that publishes its tasks through a given agent."""
    run = run_pipeline("# R\nR-1. Users can log in with email and password.", FakeProvider(), tmp_path).run_dir

    def publish(runner, **kwargs):
        monkeypatch.setattr(JiraMcpTracker, "from_env", classmethod(lambda cls, dry_run=True: cls("PROJ", runner, dry_run)))
        return publish_run(run, ("jira",), apply=True, **kwargs)

    return run, publish


def raising(exc):
    def runner(prompt):
        raise exc
    return runner


def receipt(run):
    return json.loads((run / "published.json").read_text())["jira"]


def test_a_cut_off_agent_leaves_its_keys_and_blocks_a_repeat(finished):
    run, publish = finished
    with pytest.raises(PartialFailure):
        publish(raising(ProviderError("claude timed out", events(None, '{"key": "PROJ-1"}'))))
    assert receipt(run)["items"] == ["PROJ-1"] and not receipt(run)["complete"] and "history" not in receipt(run)
    with pytest.raises(PublishBlocked, match="PROJ-1"):
        publish(raising(AssertionError("must not run")))


def test_even_a_killed_process_leaves_an_unfinished_entry(finished):
    run, publish = finished
    with pytest.raises(KeyboardInterrupt):
        publish(raising(KeyboardInterrupt()))
    assert receipt(run)["complete"] is False
    with pytest.raises(PublishBlocked):
        publish(raising(AssertionError("must not run")))


def test_when_nothing_was_created_for_certain_a_repeat_is_free(finished):
    run, publish = finished
    with pytest.raises(NothingCreated):
        publish(raising(NotStarted("the MCP tools did not load")))
    assert not (run / "published.json").exists()
    count = len(publish_mod.JiraMcpTracker("PROJ").create_tasks((run / "tasks.md").read_text()))
    publish(lambda prompt: "\n".join(f"PROJ-{n + 1} | t" for n in range(count)))
    assert receipt(run)["complete"] and len(receipt(run)["items"]) == count and "history" not in receipt(run)


def jira_result(number, project="PROJ"):
    return json.dumps({"data": {"id": f"100{number}", "key": f"{project}-{number}"}})


def test_a_key_that_no_call_created_is_not_taken_from_the_answer(monkeypatch):
    with pytest.raises(PartialFailure, match="PROJ-24 is not in the results") as error:
        report(monkeypatch, events("PROJ-41 | a\nPROJ-24 | b", jira_result(41), jira_result(42)), ["a", "b"])
    assert error.value.created == ["PROJ-41", "PROJ-42"]
    with pytest.raises(PartialFailure) as error:
        report(monkeypatch, events("DEMO-16 | a", '{"id":17}'), ["a"], "DEMO")
    assert error.value.created == ["DEMO-17"]


def test_an_item_nobody_asked_for_is_reported(monkeypatch):
    with pytest.raises(PartialFailure, match="more issues were created than asked for") as error:
        report(monkeypatch, events("PROJ-1 | a", jira_result(1), jira_result(2)), ["a"])
    assert error.value.created == ["PROJ-1", "PROJ-2"]
    with pytest.raises(PartialFailure, match="OTHER-5 was created outside project PROJ") as error:
        report(monkeypatch, events("PROJ-1 | a", jira_result(1), jira_result(5, "OTHER")), ["a"])
    assert error.value.created == ["PROJ-1"]


@pytest.mark.parametrize("result", ["Created.", '{"status": true}'])
def test_a_result_without_a_readable_key_does_not_stop_a_good_report(monkeypatch, result):
    assert report(monkeypatch, events("PROJ-1 | a\nPROJ-2 | b", jira_result(1), result), ["a", "b"]) == ["PROJ-1", "PROJ-2"]


def test_a_rejected_call_that_was_repeated_is_not_an_extra_item(monkeypatch):
    assert report(monkeypatch, events("PROJ-1 | a", '{"repairHint": "add a summary"}', jira_result(1)), ["a"]) == ["PROJ-1"]


def test_a_key_mentioned_in_the_text_of_a_case_is_not_the_created_one(monkeypatch):
    result = '{"result": {"suite": {"id": 3}, "id": 7, "description": "See DEMO-2"}}'
    assert report(monkeypatch, events("DEMO-7 | a", result), ["a"], "DEMO") == ["DEMO-7"]


def test_the_receipt_is_never_without_an_entry_after_the_agent_wrote(finished, monkeypatch):
    run, publish = finished
    count = len(publish_mod.JiraMcpTracker("PROJ").create_tasks((run / "tasks.md").read_text()))
    states = []

    def answer(prompt):
        real = publish_mod.write_receipt
        monkeypatch.setattr(publish_mod, "write_receipt", lambda path, journal: (states.append(dict(journal)), real(path, journal)))
        return "\n".join(f"PROJ-{n + 1} | t" for n in range(count))

    publish(answer)
    assert len(states) == 1 and states[0]["jira"]["complete"] is True


def test_a_failed_write_leaves_the_old_receipt_whole(tmp_path, monkeypatch):
    publish_mod.write_receipt(tmp_path, {"jira": {"items": ["PROJ-1"]}})

    def full(*args):
        raise OSError("no space left")

    monkeypatch.setattr(publish_mod.os, "replace", full)
    with pytest.raises(OSError):
        publish_mod.write_receipt(tmp_path, {})
    assert receipt(tmp_path)["items"] == ["PROJ-1"]


def test_the_agent_starts_in_an_empty_folder_and_still_finds_its_config(monkeypatch, tmp_path):
    (tmp_path / "mcp.json").write_text("{}")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("R2T_MCP_CONFIG", "mcp.json")
    seen = {}

    def fake(argv, prompt, cwd=None, **kwargs):
        seen.update(config=argv[argv.index("--mcp-config") + 1], files=os.listdir(cwd or "."))
        return events("PROJ-1 | a", jira_result(1))

    monkeypatch.setattr(agent, "run_cli", fake)
    agent.claude_runner("R2T_NONE", CREATE)("p")
    assert seen["files"] == [] and os.path.isabs(seen["config"]) and os.path.samefile(seen["config"], tmp_path / "mcp.json")
