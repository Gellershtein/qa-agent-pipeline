"""The AI orchestrator: it accepts, returns once or stops, and only a proven remark counts."""

import json
import re

import pytest

from qa_agent_pipeline.connectors.errors import ConfigError
from qa_agent_pipeline.gates import HumanEscalation
from qa_agent_pipeline.pipeline import RunControl, run_pipeline
from qa_agent_pipeline.providers.base import LLMProvider, LLMResponse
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
