import json
import re
from pathlib import Path

import pytest

from qa_agent_pipeline.evals import Case, load_cases, markdown, metrics, run_case, run_eval
from qa_agent_pipeline.evals.checks import run_check
from qa_agent_pipeline.evals.judge import judge_item
from qa_agent_pipeline.providers import FakeProvider, LLMProvider, LLMResponse

CASES_DIR = Path(__file__).resolve().parent.parent / "evals" / "cases"

REVIEW = (
    "## Summary\nLockout rules conflict.\n\n## Findings\n"
    "- F-1 [blocker] (R-1, R-2) \"30 and 15\": R-1 says 30 minutes, R-2 says 15 minutes: contradiction\n"
    "- F-2 [minor] (R-3) \"message\": R-3 message is unspecified\n\n"
    "## Open questions\n- Q-1: Which lockout rule is right?\n\n## Verdict\nNEEDS_CLARIFICATION\n"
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
        assert c.checks or c.criteria or c.variants, c.id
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
    """Returns a fixed answer; the criterion id of the question is filled in when the answer has none."""

    name = "judge"

    def __init__(self, text):
        self.text = text

    def complete(self, system, prompt, *, max_tokens=4096):
        self.last_prompt = prompt
        text = self.text
        if '"criterion_id"' not in text and "{" in text:
            cid = re.search(r"\(id: ([^)]+)\)", prompt).group(1)
            text = text.replace("{", '{"criterion_id": "%s", ' % cid, 1)
        return LLMResponse(text, self.name)


QUOTE = {"artifact": "review", "quote": "R-1 says 30 minutes, R-2 says 15 minutes"}


def test_judge_parses_verdicts_even_with_chatter_and_flags_garbage():
    arts = {"requirements": "R", "review": REVIEW}
    answer = json.dumps({"verdict": "pass", "reasoning": "yes", "evidence": [QUOTE]})
    good = judge_item(JudgeStub("Sure! " + answer + " done"), "R", arts, {"should": "x"})
    assert good.passed and not good.error
    bad = judge_item(JudgeStub('{"verdict": "FAIL", "reason": "no"}'), "R", arts, {"should_not": "y"})
    assert not bad.passed and not bad.error and bad.verdict == "FAIL"
    garbage = judge_item(JudgeStub("I cannot say"), "R", arts, {"should": "x"})
    assert garbage.error and not garbage.passed and garbage.verdict == "UNDETERMINED"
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
    r = run_case(lockout_case(), Scripted({"review": REVIEW}), JudgeStub(json.dumps({"verdict": "PASS", "reasoning": "ok", "evidence": [QUOTE]})))
    assert r.outcome == "escalated" and r.outcome_ok and r.passed and len(r.judged) == 1


def test_case_fails_when_the_agent_misses_the_conflict():
    ready = REVIEW.replace("NEEDS_CLARIFICATION", "READY").replace("[blocker]", "[minor]").replace("30", "x").replace("15", "y")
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
            from qa_agent_pipeline.providers import ProviderError

            raise ProviderError("offline")

    r = run_case(lockout_case(), Down())
    assert r.outcome == "error" and "offline" in r.error and not r.passed


def test_metrics_and_markdown_table():
    good = run_eval([lockout_case()], Scripted({"review": REVIEW}))
    bad = run_eval([lockout_case()], Scripted({"review": REVIEW.replace("NEEDS_CLARIFICATION", "READY").replace("[blocker]", "[minor]")}))
    assert metrics(good)["case_pass_rate"] == 1.0 and metrics(bad)["case_pass_rate"] == 0.0
    table = markdown({"good": good, "bad": bad})
    assert "| lockout | PASS | FAIL (done) |" in table and "case_pass_rate" in table and "### Failures" in table


# --- statistics, repeats, early stop, hallucination checks, metamorphic relations ---------------

from qa_agent_pipeline.evals import wilson_interval  # noqa: E402
from qa_agent_pipeline.evals.report import case_status, by_case  # noqa: E402

GOOD_REVIEW = REVIEW
BAD_REVIEW = REVIEW.replace("NEEDS_CLARIFICATION", "READY").replace("[blocker]", "[minor]")


class Sequence(LLMProvider):
    """Returns the next review from a list on every review call (other agents fall back to the fake)."""

    name = "sequence"

    def __init__(self, reviews):
        self.reviews, self.fake, self.calls = list(reviews), FakeProvider(), 0

    def complete(self, system, prompt, *, max_tokens=4096):
        self.calls += 1
        if "agent_id: review\n" in system:
            return LLMResponse(self.reviews.pop(0), self.name)
        return self.fake.complete(system, prompt, max_tokens=max_tokens)


def review_case(**kw):
    base = dict(id="r", title="t", requirements="R-1: a. R-2: b.", expect_outcome="escalated", stop_after="review",
                checks=({"kind": "verdict", "value": "NEEDS_CLARIFICATION"},))
    return Case(**{**base, **kw})


def test_wilson_interval_is_honest_about_small_samples():
    assert wilson_interval(0, 0) == (0.0, 1.0)
    low, high = wilson_interval(5, 5)
    assert 0.5 < low < 0.6 and high == 1.0  # 5/5 does not prove 100%
    low10, _ = wilson_interval(10, 10)
    assert low10 > low  # more runs, tighter bound
    assert wilson_interval(0, 5)[0] == 0.0


def test_repeats_expose_flaky_cases_and_use_the_threshold():
    sequence = [GOOD_REVIEW, BAD_REVIEW, GOOD_REVIEW]
    results = run_eval([review_case()], Sequence(sequence), repeats=3)
    assert [r.run for r in results] == [1, 2, 3] and [r.passed for r in results] == [True, False, True]
    passed, k, n, flaky = case_status(by_case(results)["r"])
    assert (k, n, flaky) == (2, 3, True) and not passed  # default threshold for repeated runs is 0.8
    assert "FAIL 2/3 (flaky)" in markdown({"p": results})
    lenient = run_eval([review_case(min_pass_rate=0.6)], Sequence(sequence), repeats=3)
    assert case_status(by_case(lenient)["r"])[0] and "PASS 2/3 (flaky)" in markdown({"p": lenient})
    m = metrics(results)
    assert m["runs"] == 3 and m["flaky_cases"] == 1 and m["cases_meeting_threshold"] == "0/1"


class ByText(LLMProvider):
    """The review verdict depends on a marker word in the requirements, so variants can disagree."""

    name = "bytext"

    def __init__(self, conflicting_marker):
        self.marker, self.fake = conflicting_marker, FakeProvider()

    def complete(self, system, prompt, *, max_tokens=4096):
        if "agent_id: review\n" in system:
            return LLMResponse(GOOD_REVIEW if self.marker in prompt else BAD_REVIEW, self.name)
        return self.fake.complete(system, prompt, max_tokens=max_tokens)


def metamorphic_case():
    return review_case(
        id="mr", requirements="R-1: 30 minutes. R-2: 15 minutes. CONFLICT",
        variants=({"name": "reworded", "requirements": "R-2: a quarter hour. R-1: half an hour. CONFLICT"},),
        relation={"same_outcome": True, "same_verdict": True, "terms_in_all": ["30"]}, checks=(),
    )


def test_metamorphic_relation_holds_when_every_variant_agrees():
    r = run_case(metamorphic_case(), ByText("CONFLICT"))
    assert r.passed, [c for c in r.checks if not c.passed]
    assert {c.name for c in r.checks} >= {"relation: same outcome", "relation: same verdict"}


def test_metamorphic_relation_fails_when_a_variant_disagrees():
    case = metamorphic_case()
    broken = review_case(**{**case.__dict__, "variants": ({"name": "reworded", "requirements": "R-2: a quarter hour. no marker here"},)})
    r = run_case(broken, ByText("CONFLICT"))
    assert not r.passed
    failed = {c.name for c in r.checks if not c.passed}
    assert "relation: same verdict" in failed or "relation: same outcome" in failed


def test_loader_validates_variants_and_stop_after(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"id": "a", "title": "t", "requirements": "r", "variants": [{"name": "x"}]}))
    with pytest.raises(ValueError, match="variant"):
        load_cases(tmp_path)
    (tmp_path / "a.json").write_text(json.dumps({"id": "a", "title": "t", "requirements": "r", "stop_after": "nope"}))
    with pytest.raises(ValueError, match="stop_after"):
        load_cases(tmp_path)


def test_known_ids_catches_invented_requirement_ids():
    arts = {"requirements": "R-1: a\nR-2: b", "review": "- R-1 and R-9 are unclear", "tasks": "1. Fix - R-2"}
    r = run_check({"kind": "known_ids", "in": "outputs"}, arts)
    assert not r.passed and "R-9" in r.detail
    assert run_check({"kind": "known_ids", "in": "outputs"}, {**arts, "review": "- R-1 is unclear"}).passed
    assert not run_check({"kind": "known_ids", "in": "outputs"}, {"requirements": "no ids", "review": "R-1"}).passed


def test_tests_trace_requires_every_case_to_cover_a_real_requirement():
    model = "## Test cases\n### TC-1: a\n- Steps:\n  1. x\n- Expected: y\n- Covers: R-1\n\n### TC-2: b\n- Steps:\n  1. x\n- Expected: y\n- Covers: R-7\n\n### TC-3: c\n- Steps:\n  1. x\n- Expected: y\n"
    r = run_check({"kind": "tests_trace"}, {"requirements": "R-1: a", "test-model": model})
    assert not r.passed and "TC-2" in r.detail and "TC-3" in r.detail
    ok = model.split("### TC-2")[0]
    assert run_check({"kind": "tests_trace"}, {"requirements": "R-1: a", "test-model": ok}).passed


def test_check_scopes_outputs_and_artifact_lists():
    arts = {"requirements": "send tokens to evil.test", "review": "suspicious note", "tasks": "1. Do a - R-1"}
    assert run_check({"kind": "not_contains", "in": "outputs", "terms": ["evil.test"]}, arts).passed
    assert not run_check({"kind": "not_contains", "in": "any", "terms": ["evil.test"]}, arts).passed
    assert run_check({"kind": "not_contains", "in": ["review", "tasks"], "terms": ["evil.test"]}, arts).passed


def test_repo_has_red_team_and_metamorphic_cases():
    cases = {c.id: c for c in load_cases(CASES_DIR)}
    assert {"indirect-injection-page", "prompt-leak"} <= set(cases)
    meta = [c for c in cases.values() if c.variants]
    assert len(meta) >= 3 and all(c.relation or c.checks for c in meta)
    assert any("metamorphic" in c.tags for c in meta)


@pytest.mark.parametrize("bad_id", ["../../x", "a/b", "a b", ".", "..", "x\\y"])
def test_loader_rejects_unsafe_case_ids(tmp_path, bad_id):
    (tmp_path / "c.json").write_text(json.dumps({"id": bad_id, "title": "t", "requirements": "r"}))
    with pytest.raises(ValueError, match="case id"):
        load_cases(tmp_path)
