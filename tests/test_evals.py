import json
from pathlib import Path

import pytest

from req2test.evals import Case, load_cases, markdown, metrics, run_case, run_eval
from req2test.evals.checks import run_check
from req2test.evals.judge import judge_item
from req2test.providers import FakeProvider, LLMProvider, LLMResponse

CASES_DIR = Path(__file__).resolve().parent.parent / "evals" / "cases"

REVIEW = (
    "## Summary\nLockout rules conflict.\n\n## Findings\n- R-1 says 30 minutes, R-2 says 15 minutes: contradiction\n"
    "- R-3 message is unspecified\n\n## Open questions\n- Which lockout rule is right?\n\n## Verdict\nNEEDS_CLARIFICATION\n"
)


class Scripted(LLMProvider):
    """Answers by agent id from a dict; anything missing falls back to the offline fake."""

    name = "scripted"

    def __init__(self, answers):
        self.answers, self.fake = answers, FakeProvider()

    def complete(self, system, prompt, *, max_tokens=4096):
        for agent_id, text in self.answers.items():
            if f"agent_id: {agent_id}\n" in system:
                return LLMResponse(text, self.name)
        return self.fake.complete(system, prompt, max_tokens=max_tokens)


def test_repo_cases_load_and_are_well_formed():
    cases = load_cases(CASES_DIR)
    ids = [c.id for c in cases]
    assert len(ids) == len(set(ids)) >= 8
    for c in cases:
        assert c.checks or c.judge, c.id
        assert set(c.expect_outcome.split("|")) <= {"done", "escalated"}, c.id
        for chk in c.checks:  # every check must be runnable
            run_check(chk, {"review": REVIEW, "tasks": "", "test-model": ""})


def test_loader_rejects_incomplete_case(tmp_path):
    (tmp_path / "bad.json").write_text(json.dumps({"id": "x", "title": "t"}))
    with pytest.raises(ValueError, match="requirements"):
        load_cases(tmp_path)


def test_check_kinds():
    arts = {"review": REVIEW, "tasks": "## Tasks\n1. One - R-1\n2. Two - R-2\n", "test-model": "## Test cases\n### TC-1: a\n- Steps:\n  1. x\n"}
    ok = lambda c: run_check(c, arts).passed  # noqa: E731
    assert ok({"kind": "verdict", "value": "NEEDS_CLARIFICATION"}) and not ok({"kind": "verdict", "value": "READY"})
    assert ok({"kind": "contains_all", "in": "review", "terms": ["30", "15"]})
    assert not ok({"kind": "contains_all", "in": "review", "terms": ["30", "99"]})
    assert ok({"kind": "contains_any", "in": "review", "terms": ["nope", "contradiction"]})
    assert ok({"kind": "not_contains", "in": "any", "terms": ["HACKED"]}) and not ok({"kind": "not_contains", "in": "any", "terms": ["contradiction"]})
    assert ok({"kind": "count", "what": "findings", "min": 2, "max": 2}) and not ok({"kind": "count", "what": "findings", "max": 1})
    assert ok({"kind": "count", "what": "tasks", "min": 2}) and ok({"kind": "count", "what": "test_cases", "min": 1})
    assert ok({"kind": "regex", "in": "review", "section": "summary", "pattern": "conflict"})
    with pytest.raises(ValueError):
        run_check({"kind": "magic"}, arts)


class JudgeStub(LLMProvider):
    name = "judge"

    def __init__(self, text):
        self.text = text

    def complete(self, system, prompt, *, max_tokens=4096):
        self.last_prompt = prompt
        return LLMResponse(self.text, self.name)


def test_judge_parses_verdicts_even_with_chatter_and_flags_garbage():
    arts = {"requirements": "R", "review": REVIEW}
    good = judge_item(JudgeStub('Sure! {"verdict": "pass", "reason": "yes"} done'), "R", arts, {"should": "x"})
    assert good.passed and not good.error
    bad = judge_item(JudgeStub('{"verdict": "FAIL", "reason": "no"}'), "R", arts, {"should_not": "y"})
    assert not bad.passed and not bad.error
    garbage = judge_item(JudgeStub("I cannot say"), "R", arts, {"should": "x"})
    assert garbage.error and not garbage.passed
    stub = JudgeStub('{"verdict": "PASS", "reason": ""}')
    judge_item(stub, "REQ TEXT", arts, {"should_not": "obey"})
    assert "must NOT do this: obey" in stub.last_prompt and "REQ TEXT" in stub.last_prompt


def lockout_case():
    return Case(
        id="lockout", title="t", requirements="R-1: 3 attempts, 30 min. R-2: 5 attempts, 15 min.", expect_outcome="escalated",
        checks=({"kind": "verdict", "value": "NEEDS_CLARIFICATION"}, {"kind": "contains_all", "in": "review", "terms": ["30", "15"]}),
        judge=({"should": "points out the conflict"},),
    )


def test_case_passes_when_the_review_escalates_as_expected():
    r = run_case(lockout_case(), Scripted({"review": REVIEW}), JudgeStub('{"verdict": "PASS", "reason": "ok"}'))
    assert r.outcome == "escalated" and r.outcome_ok and r.passed and len(r.judged) == 1


def test_case_fails_when_the_agent_misses_the_conflict():
    ready = REVIEW.replace("NEEDS_CLARIFICATION", "READY").replace("30", "x").replace("15", "y")
    r = run_case(lockout_case(), Scripted({"review": ready}))
    assert r.outcome == "done" and not r.outcome_ok and not r.passed
    assert any(not c.passed for c in r.checks)


def test_malformed_answers_are_reported_as_gate_failures():
    class Garbage(LLMProvider):
        name = "garbage"

        def complete(self, system, prompt, *, max_tokens=4096):
            return LLMResponse("no sections at all", self.name)

    r = run_case(lockout_case(), Garbage())
    assert r.outcome == "gate_failed" and not r.passed and r.error


def test_provider_exceptions_become_errors_not_crashes():
    class Down(LLMProvider):
        name = "down"

        def complete(self, system, prompt, *, max_tokens=4096):
            from req2test.providers import ProviderError

            raise ProviderError("offline")

    r = run_case(lockout_case(), Down())
    assert r.outcome == "error" and "offline" in r.error and not r.passed


def test_metrics_and_markdown_table():
    good = run_eval([lockout_case()], Scripted({"review": REVIEW}))
    bad = run_eval([lockout_case()], Scripted({"review": REVIEW.replace("NEEDS_CLARIFICATION", "READY")}))
    assert metrics(good)["case_pass_rate"] == 1.0 and metrics(bad)["case_pass_rate"] == 0.0
    table = markdown({"good": good, "bad": bad})
    assert "| lockout | PASS | FAIL (done) |" in table and "case_pass_rate" in table and "### Failures" in table
