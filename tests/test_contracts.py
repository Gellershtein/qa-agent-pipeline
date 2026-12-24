import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.gates import check_gate
from qa_agent_pipeline.providers import FakeProvider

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


def with_issue(line):
    return canned("autotests-review").replace("## Issues", f"## Issues\n{line}")


@pytest.mark.parametrize("who", ["TC-1 to TC-7", "TC-3, TC-4, TC-12 to TC-21, TC-23", "TC-1 and TC-2", "TC-1, TC-2, and TC-3", "TC-1 по TC-3", "all tests", "All test cases"])
def test_a_reviewer_may_name_a_range_of_cases_or_all_tests(who):
    assert not issues("autotests-review", with_issue(f"- [high] {who}: the steps are commented out -> restore them"))


@pytest.mark.parametrize("who", ["some tests", "file names", "TC-1 to the end", "all", "TC-1 TC-2"])
def test_a_reviewer_remark_without_a_clear_subject_is_sent_back(who):
    assert issues("autotests-review", with_issue(f"- [high] {who}: the steps are commented out -> restore them"))


def test_a_plain_remark_may_follow_the_risks():
    report = canned("report")
    risk = "- [medium] The lockout threshold is unknown (Q-1, R-2)."
    assert risk in report
    assert not issues("report", report.replace(risk, risk + "\n\nThe results of the agents do not contradict each other."))


@pytest.mark.parametrize("line", ["- the lockout is unknown", "1. the lockout is unknown", "* the lockout", "High: the lockout is unknown", "[high] the lockout"])
def test_a_risk_in_a_wrong_shape_does_not_pass_as_a_remark(line):
    report = canned("report")
    risk = "- [medium] The lockout threshold is unknown (Q-1, R-2)."
    assert any("Risks" in i for i in issues("report", report.replace(risk, f"{risk}\n{line}")))


def test_risks_cannot_be_prose_only():
    risk = "- [medium] The lockout threshold is unknown (Q-1, R-2)."
    assert any("Risks" in i for i in issues("report", canned("report").replace(risk, "The lockout threshold is unknown.")))


def test_a_finding_id_in_lower_case_is_read():
    text = canned("review").replace("- F-1 [major]", "- f-1 [major]")
    assert issues("review", text) == []
    again = text.replace("## Open questions", '- F-1 [minor] (R-1) "x": wording.\n\n## Open questions')
    assert any("unique" in i for i in issues("review", again))


@pytest.mark.parametrize("heading", ["### TC-3 - Extra scenario", "### TC-3 \u2014 Extra scenario", "### TC-3:", "### **TC-3**: Extra scenario", "### TC 3: Extra scenario"])
def test_a_case_whose_heading_cannot_be_read_is_sent_back(heading):
    text = canned("test-model").replace("## Coverage", f"{heading}\n- Expected: ok\n\n## Coverage")
    assert any("TC-1: title" in i for i in issues("test-model", text))


def test_a_heading_that_groups_cases_is_not_a_case():
    assert issues("test-model", canned("test-model").replace("### TC-2:", "### Negative cases\n\n### TC-2:")) == []
