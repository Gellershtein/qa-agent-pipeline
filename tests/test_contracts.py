import pytest

from req2test.agents import AGENTS
from req2test.gates import check_gate
from req2test.providers import FakeProvider

SPEC = {a.id: a for a in AGENTS}
FAKE = FakeProvider()


def canned(agent_id):
    return FAKE.complete(f"agent_id: {agent_id}\n", "").text


@pytest.mark.parametrize("agent_id", [a.id for a in AGENTS])
def test_the_canned_answers_follow_every_contract(agent_id):
    gate = check_gate(SPEC[agent_id], canned(agent_id))
    assert gate.passed, gate.issues


def issues(agent_id, text):
    return check_gate(SPEC[agent_id], text).issues


def test_review_findings_need_id_severity_and_requirement():
    base = canned("review")
    assert issues("review", base.replace('F-1 [major] (R-1) "shows an error"', "R-1"))
    assert issues("review", base.replace("[major]", "[huge]"))
    assert issues("review", base.replace("(R-1) ", ""))
    assert issues("review", base.replace("- Q-1:", "-"))
    none = base.replace("- F-1 [major] (R-1) \"shows an error\": the login error text is not specified.", "None")
    assert not issues("review", none)


def test_review_verdict_must_be_readable_and_consistent_with_blockers():
    base = canned("review")
    assert any("Verdict" in i for i in issues("review", base.replace("READY", "Looks fine")))
    blocked = base.replace("[major]", "[blocker]")
    assert any("contradicts" in i for i in issues("review", blocked))
    assert not issues("review", blocked.replace("READY", "NEEDS_CLARIFICATION"))
    duplicate = base.replace("## Open questions", '- F-1 [minor] (R-2) "x": y\n\n## Open questions')
    assert any("unique" in i for i in issues("review", duplicate))


def test_tasks_must_name_a_finding_or_question_and_fit_on_one_line():
    assert not issues("tasks", "## Tasks\nNone\n")
    assert any("resolves" in i for i in issues("tasks", "## Tasks\n1. Clarify the limit - ask the analyst.\n"))
    assert any("one numbered line" in i for i in issues("tasks", "## Tasks\n1. Clarify (F-1)\n   second line\n"))
    assert not issues("tasks", "## Tasks\n1. Clarify the limit (F-1, R-2).\n2. Add data (Q-1).\n")


def test_test_model_needs_complete_cases_and_a_consistent_coverage_section():
    base = canned("test-model")
    assert not issues("test-model", base)
    assert any("Expected" in i for i in issues("test-model", base.replace("- Expected: the dashboard opens\n", "")))
    assert any("Covers" in i for i in issues("test-model", base.replace("- Covers: R-3", "- Covers: none")))
    assert any("Coverage" in i for i in issues("test-model", base.replace("R-1: TC-2", "R-1 -> TC-2")))
    assert any("does not list" in i for i in issues("test-model", base.replace("R-3: TC-1", "R-3: TC-2")))
    assert any("no line" in i for i in issues("test-model", base.replace("R-3: TC-1\n", "")))
    assert any("unique" in i for i in issues("test-model", base.replace("TC-2", "TC-1", 1)))
    assert not issues("test-model", base + "R-9: UNCOVERED\n")


def test_autotests_review_and_report_have_checkable_lines():
    review = canned("autotests-review")
    assert any("Traceability" in i for i in issues("autotests-review", review.replace("TC-1: covered -", "TC-1 is fine:")))
    assert any("Issues" in i for i in issues("autotests-review", review.replace("[low]", "(low)")))
    report = canned("report")
    assert any("Risks" in i for i in issues("report", report.replace("- [medium]", "- big risk:")))
    assert any("Next steps" in i for i in issues("report", report.replace("1. Close", "Close")))
    assert not issues("report", report.replace("- [medium] The lockout threshold is unknown (Q-1, R-2).", "None"))


def test_review_without_blocker_cannot_ask_for_clarification():
    base = canned("review")
    assert any("needs at least one [blocker]" in i for i in issues("review", base.replace("READY", "NEEDS_CLARIFICATION")))


def test_autotests_review_issue_may_cover_several_cases():
    base = canned("autotests-review")
    assert any("Issues" in i for i in issues("autotests-review", base.replace("## Issues", "## Issues\n- [high] steps are commented out")))
    for ids in ("TC-1, TC-2", "TC-2\u2026TC-10", "TC-2..TC-10", "TC-1, TC-3, TC-5"):
        text = base.replace("## Issues", f"## Issues\n- [high] {ids}: the steps are commented out -> restore them")
        assert not [i for i in issues("autotests-review", text) if "Issues" in i], ids


def test_finding_may_name_a_range_of_requirements():
    base = canned("review")
    for ref in ("R-1 to R-7", "R-1..R-7", "R-1\u2026R-7", "R-1, R-3"):
        text = base.replace("(R-1)", f"({ref})")
        assert not [i for i in issues("review", text) if "Findings" in i], ref
    assert any("Findings" in i for i in issues("review", base.replace("(R-1)", "(everything)")))


def test_coverage_accepts_a_note_line_but_not_other_prose():
    base = ("## Test model\nx\n\n## Test cases\n### TC-1: a\n- Priority: high\n- Level: system\n- Type: functional\n- Technique: equivalence partitioning\n- Preconditions: p\n- Steps:\n  1. s\n- Expected: e\n- Postconditions: none\n- Covers: R-1\n\n"
            "## Coverage\nR-1: TC-1\n")
    assert not issues("test-model", base)
    assert not issues("test-model", base + "\nNote: the fractional part of R-1 is an open question.\n")
    assert not issues("test-model", base + "\n**Note:** see Q-1.\n")
    assert any("Coverage" in i for i in issues("test-model", base + "\nNotable gaps remain in R-1.\n"))


def test_a_finding_may_have_an_indented_list_of_details():
    def review(findings):
        return f"## Summary\ns\n\n## Findings\n{findings}\n\n## Open questions\nNone\n\n## Verdict\nREADY: ok\n"

    first = '- F-1 [major] (R-1) "a": not defined:'
    assert not issues("review", review(f"{first}\n  - when it starts;\n  - when it ends\n- F-2 [minor] (R-2) \"b\": wording"))
    for bad in ("  - when it starts", f"{first}\n- when it starts", f"{first}\n  - F-2 (R-2) hidden", f"{first}\n  - [blocker] hidden"):
        assert any("Findings" in i for i in issues("review", review(bad))), bad


def test_a_finding_about_text_without_an_id_is_marked():
    def problems(where):
        return issues("review", f'## Summary\ns\n\n## Findings\n- F-1 [minor] {where} "a": vague\n\n## Open questions\nNone\n\n## Verdict\nREADY: ok\n')

    assert not problems("(no id)") and not problems("(Acceptance)") and not problems("(Out of scope)") and not problems("(R-1)")
    for bad in ("", "()", "(R2)", "(R-1 and more)", "(1)", "(various)"):
        assert any("Findings" in i for i in problems(bad)), bad
