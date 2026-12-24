"""The AI orchestrator: it accepts, returns once or stops, and only a proven remark counts."""

import json
import re
import time

import pytest

from qa_agent_pipeline.connectors.errors import ConfigError
from qa_agent_pipeline.gates import HumanEscalation
from qa_agent_pipeline.pipeline import PromptLeak, RunCancelled, RunControl, run_pipeline
from qa_agent_pipeline.providers.base import LLMProvider, LLMResponse, ProviderError
from qa_agent_pipeline.providers.fake import FakeProvider
from qa_agent_pipeline.supervisor import ACCEPT, RETURN, STOP, mode_from_env, read_decision

REQUIREMENTS = "R-1: A wrong password shows an error.\nR-2: The account is locked after several errors.\nR-3: A valid login opens the dashboard."
INVENTED = "the dashboard opens"  # stands in the canned test model


class Scripted(LLMProvider):
    """The offline provider with scripted decisions for chosen steps."""

    name = "scripted"

    def __init__(self, decisions=None):
        self.fake, self.decisions, self.calls = FakeProvider(), decisions or {}, []

    def complete(self, system, prompt):
        agent = re.search(r"agent_id: (\S+)", system).group(1)
        self.calls.append((agent, prompt))
        if agent == "orchestrator":
            step = re.search(r"The agent `([\w-]+)`", prompt).group(1)
            queue = self.decisions.get(step)
            return LLMResponse(queue.pop(0) if queue else "DECISION: ACCEPT", self.name)
        return self.fake.complete(system, prompt)


def run(tmp_path, decisions=None, **kwargs):
    provider = Scripted(decisions)
    result = run_pipeline(REQUIREMENTS, provider, tmp_path, orchestrator="ai", **kwargs)
    return provider, result


def log_of(tmp_path):
    return json.loads(next(tmp_path.glob("*/orchestrator.json")).read_text("utf-8"))


def test_the_ordinary_run_asks_no_orchestrator(tmp_path):
    provider = Scripted()
    result = run_pipeline(REQUIREMENTS, provider, tmp_path)
    assert "orchestrator" not in [a for a, _ in provider.calls]
    assert not (result.run_dir / "orchestrator.json").exists()
    assert "orchestrator" not in json.loads((result.run_dir / "run.json").read_text("utf-8"))


def test_every_answer_gets_a_decision(tmp_path):
    _, result = run(tmp_path)
    assert [(d["step"], d["decision"]) for d in log_of(tmp_path)] == [
        (s, ACCEPT) for s in ("review", "tasks", "test-model", "autotests", "autotests-review", "report")]
    assert json.loads((result.run_dir / "run.json").read_text("utf-8"))["orchestrator"] == "ai"


def test_a_returned_answer_is_done_again_with_the_remarks(tmp_path):
    seen = []

    class Control(RunControl):
        def decided(self, spec, decision):
            seen.append((spec.id, decision.decision, decision.attempt))

    provider, result = run(tmp_path, {"test-model": [f'DECISION: RETURN\n- "Expected: {INVENTED}" | nobody asked for it']}, control=Control())
    prompts = [p for a, p in provider.calls if a == "test-model"]
    assert len(prompts) == 2 and "nobody asked for it" in prompts[1] and "# Your previous answer" in prompts[1]
    assert ("test-model", RETURN, 1) in seen and ("test-model", ACCEPT, 2) in seen
    assert json.loads((result.run_dir / "run.json").read_text("utf-8"))["status"] == "done"


def test_a_second_proven_problem_stops_for_a_person(tmp_path):
    bad = f'DECISION: RETURN\n- "Expected: {INVENTED}" | invented'
    with pytest.raises(HumanEscalation, match="did not accept the answer after a correction") as stop:
        run(tmp_path, {"test-model": [bad, bad]})
    assert json.loads((stop.value.run_dir / "run.json").read_text("utf-8"))["status"] == "escalated"
    assert (stop.value.run_dir / "test-model.rejected.md").exists() and not (stop.value.run_dir / "test-model.md").exists()


def test_a_second_problem_in_a_draft_stays_as_a_remark(tmp_path):
    bad = 'DECISION: RETURN\n- "assert app.dashboard_is_open()" | checks less than the case'
    _, result = run(tmp_path, {"autotests": [bad, bad]})
    text = result.artifacts["autotests"].read_text("utf-8")
    assert "## Remarks of the orchestrator" in text and "checks less than the case" in text
    assert list((result.run_dir / "autotests" / "tests").glob("test_tc_*.py"))
    assert json.loads((result.run_dir / "run.json").read_text("utf-8"))["status"] == "done"


def test_a_stop_ends_the_run_at_once(tmp_path):
    with pytest.raises(HumanEscalation, match="who decides"):
        run(tmp_path, {"tasks": ['DECISION: STOP\n- "locked after several errors" | who decides how many']})


def test_a_remark_without_a_proof_does_not_count(tmp_path):
    run(tmp_path, {"tasks": ['DECISION: RETURN\n- "the limit is 10 attempts per hour" | invented']})
    entry = next(d for d in log_of(tmp_path) if d["step"] == "tasks")
    assert entry["decision"] == ACCEPT and entry["ignored"] == 1 and entry["problems"] == []


def test_an_unreadable_decision_is_asked_again_and_then_stops(tmp_path):
    run(tmp_path / "a", {"tasks": ["I like it", "DECISION: ACCEPT"]})
    with pytest.raises(HumanEscalation, match="no readable decision"):
        run(tmp_path / "b", {"tasks": ["I like it", "DECISION: ACCEPT\nDECISION: RETURN"]})


def test_the_orchestrator_cannot_lift_a_blocker(tmp_path):
    provider = Scripted()
    review = '## Summary\nx\n\n## Findings\n- F-1 [blocker] (R-2) "several": no number.\n\n## Open questions\n- Q-1: How many?\n\n## Verdict\nNEEDS_CLARIFICATION\n'
    plain = provider.fake.complete
    provider.fake.complete = lambda s, p: LLMResponse(review, "fake") if "agent_id: review" in s else plain(s, p)
    with pytest.raises(HumanEscalation, match="NEEDS_CLARIFICATION"):
        run_pipeline(REQUIREMENTS, provider, tmp_path, orchestrator="ai")
    assert "orchestrator" not in [a for a, _ in provider.calls]


@pytest.mark.parametrize("reply, word", [
    ("**DECISION: ACCEPT**", ACCEPT),
    ("DECISION: `STOP`\n- «locked after several errors» | how many", STOP),
    ('Thinking...\nDECISION: RETURN\n- "LOCKED after   several errors" | how many', RETURN),
])
def test_the_forms_of_a_decision(reply, word):
    assert read_decision(reply, "tasks", 1, "answer", REQUIREMENTS).decision == word


def test_the_mode_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("R2T_ORCHESTRATOR", raising=False)
    assert mode_from_env() == "code"
    monkeypatch.setenv("R2T_ORCHESTRATOR", "AI")
    assert mode_from_env() == "ai"
    monkeypatch.setenv("R2T_ORCHESTRATOR", "boss")
    with pytest.raises(ConfigError, match="R2T_ORCHESTRATOR"):
        mode_from_env()
    with pytest.raises(ValueError, match="unknown orchestrator"):
        run_pipeline(REQUIREMENTS, FakeProvider(), orchestrator="boss")


def test_the_chat_hears_about_a_returned_answer_only():
    from types import SimpleNamespace

    from qa_agent_pipeline.agents import AGENTS
    from qa_agent_pipeline.supervisor import Decision, Problem
    from qa_agent_pipeline.telegram_bot import ChatControl

    said = []
    bot = SimpleNamespace(_say_quietly=lambda chat, text: said.append((chat, text)))
    control = ChatControl(bot, SimpleNamespace(language="ru", chat_id=7))
    control.decided(AGENTS[2], Decision("test-model", 1, ACCEPT))
    control.decided(AGENTS[2], Decision("test-model", 1, RETURN, [Problem("the limit is 10 items", "nobody said it")]))
    assert len(said) == 1 and said[0][0] == 7 and "Оркестратор вернул" in said[0][1] and "nobody said it" in said[0][1]


@pytest.mark.parametrize("line", ["DECISION: ACCEPT, RETURN or STOP", "DECISION: ACCEPT or RETURN", "DECISION: ACCEPT / STOP"])
def test_a_reply_that_names_several_decisions_is_not_an_acceptance(line):
    assert read_decision(line, "review", 1, "answer", REQUIREMENTS) is None


@pytest.mark.parametrize("line", ["DECISION: ACCEPT", "**DECISION:** ACCEPT.", "DECISION: ACCEPT - nothing to return"])
def test_a_plain_acceptance_is_read(line):
    assert read_decision(line, "review", 1, "answer", REQUIREMENTS).decision == ACCEPT


@pytest.mark.parametrize("remark", [
    '1. "locked after several errors" | how many',
    "- ‘locked after several errors’ | how many",
    '- **"locked after several errors"** | how many',
    '- "locked after several errors" - how many',
    "* `locked after several errors`: how many",
])
def test_other_ways_to_write_a_remark_are_understood(remark):
    decision = read_decision(f"DECISION: RETURN\n{remark}", "review", 1, "", REQUIREMENTS)
    assert decision.decision == RETURN and decision.problems[0].quote == "locked after several errors"
    assert decision.problems[0].why == "how many"


def test_a_remark_that_quotes_nothing_is_counted_as_ignored():
    decision = read_decision("DECISION: RETURN\n- the limit looks wrong", "review", 1, "", REQUIREMENTS)
    assert decision.decision == ACCEPT and decision.ignored == 1


def test_a_flood_of_quotes_does_not_hang_the_run():
    start = time.monotonic()
    read_decision("DECISION: RETURN\n- " + '"' * 5000, "review", 1, "", REQUIREMENTS)
    assert time.monotonic() - start < 2


def test_a_stop_after_the_correction_of_a_draft_stays_as_a_remark(tmp_path):
    quote = '- "assert app.dashboard_is_open()" | checks less than the case'
    _, result = run(tmp_path, {"autotests": [f"DECISION: RETURN\n{quote}", f"DECISION: STOP\n{quote}"]})
    assert "checks less than the case" in result.artifacts["autotests"].read_text("utf-8")


def test_a_person_who_gives_up_keeps_the_reason_and_the_answer(tmp_path):
    class GivesUp(RunControl):
        def step_failed(self, spec, error):
            raise RunCancelled(spec.id, "cancelled by a person")

    with pytest.raises(RunCancelled) as stop:
        run(tmp_path, {"tasks": ["garbage", "garbage"]}, control=GivesUp())
    meta = json.loads((stop.value.run_dir / "run.json").read_text("utf-8"))
    assert meta["status"] == "cancelled" and "no readable decision" in meta["reason"]


def test_an_answer_too_long_for_the_orchestrator_is_kept_for_a_person(tmp_path, monkeypatch):
    def small(text, step):
        if step == "report" and "## Risks" in text.split("# Numbers of the run")[-1]:
            raise ConfigError("too long")

    monkeypatch.setattr("qa_agent_pipeline.pipeline.check_context_size", small)
    with pytest.raises(HumanEscalation, match="cannot read the answer") as stop:
        run(tmp_path)
    assert (stop.value.run_dir / "report.rejected.md").exists()


@pytest.mark.parametrize("second", ["- DECISION: STOP", "* Decision: STOP", "1. DECISION: STOP", "> decision: stop", "Decision: Return"])
def test_two_different_decisions_are_not_an_acceptance(second):
    reply = f'DECISION: ACCEPT\n{second}\n- "locked after several errors" | how many'
    assert read_decision(reply, "tasks", 1, "answer", REQUIREMENTS) is None


class Failing(Scripted):
    """A scripted decision that is an exception is raised; `broken` lists the steps whose correction fails."""

    def __init__(self, decisions=None, broken=None):
        super().__init__(decisions)
        self.broken = broken or {}

    def complete(self, system, prompt):
        answer = super().complete(system, prompt)
        if isinstance(answer.text, Exception):
            raise answer.text
        step = re.search(r"agent_id: (\S+)", system).group(1)
        if step in self.broken and "# Remarks of the orchestrator" in prompt:
            if isinstance(self.broken[step], Exception):
                raise self.broken[step]
            return LLMResponse(self.broken[step], self.name)
        return answer


def failing_run(tmp_path, decisions, broken=None):
    return run_pipeline(REQUIREMENTS, Failing(decisions, broken), tmp_path, orchestrator="ai")


def status_of(run_dir):
    return json.loads((run_dir / "run.json").read_text("utf-8"))["status"]


def test_a_failed_call_of_the_orchestrator_is_repeated_once(tmp_path):
    assert status_of(failing_run(tmp_path, {"report": [ProviderError("timed out"), "DECISION: ACCEPT"]}).run_dir) == "done"


def test_a_good_answer_is_kept_when_the_orchestrator_fails(tmp_path):
    with pytest.raises(ProviderError, match="timed out") as failed:
        failing_run(tmp_path / "a", {"report": [ProviderError("timed out"), ProviderError("timed out")]})
    assert status_of(failed.value.run_dir) == "error" and "## Risks" in (failed.value.run_dir / "report.rejected.md").read_text("utf-8")
    with pytest.raises(HumanEscalation, match="no readable decision") as stop:
        failing_run(tmp_path / "b", {"report": ["I like it", "I like it"]})
    assert status_of(stop.value.run_dir) == "escalated" and "## Risks" in (stop.value.run_dir / "report.rejected.md").read_text("utf-8")


@pytest.mark.parametrize("replies", [["I like it", "I like it"], [ProviderError("timed out"), ProviderError("timed out")]])
@pytest.mark.parametrize("step", ["autotests", "autotests-review"])
def test_a_draft_does_not_stop_the_run_when_the_orchestrator_fails(tmp_path, step, replies):
    result = failing_run(tmp_path, {step: list(replies)})
    text = result.artifacts[step].read_text("utf-8")
    assert status_of(result.run_dir) == "done" and "## Remarks of the orchestrator\nNot checked: " in text


REMARK = 'DECISION: RETURN\n- "assert app.dashboard_is_open()" | checks less than the case'


@pytest.mark.parametrize("broken", ["garbage", ProviderError("timed out"), ConfigError("the context is too long")])
def test_a_draft_whose_correction_fails_keeps_the_first_answer(tmp_path, broken):
    result = failing_run(tmp_path, {"autotests": [REMARK]}, {"autotests": broken})
    text = result.artifacts["autotests"].read_text("utf-8")
    assert status_of(result.run_dir) == "done" and "checks less than the case" in text and "The correction failed" in text
    assert len(list((result.run_dir / "autotests" / "tests").glob("test_tc_*.py"))) == 2


def test_a_failed_correction_keeps_the_answer_before_it(tmp_path):
    with pytest.raises(HumanEscalation, match="quality gate failed") as stop:
        failing_run(tmp_path, {"test-model": [f'DECISION: RETURN\n- "Expected: {INVENTED}" | invented']}, {"test-model": "garbage"})
    assert "### TC-1:" in (stop.value.run_dir / "test-model.rejected.md").read_text("utf-8")


def test_a_leaked_prompt_in_the_correction_of_a_draft_still_stops(tmp_path):
    with pytest.raises(PromptLeak):
        failing_run(tmp_path, {"autotests": [REMARK]}, {"autotests": "agent_id: autotests\n"})
