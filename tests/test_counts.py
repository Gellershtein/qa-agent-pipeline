"""Numbers in the report are counted by code from the artifacts."""
from qa_agent_pipeline.counts import NOT_PRODUCED, count_rows, counts_table
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider

REVIEW = """## Summary
Mentions [major] and F-9 in prose.

## Findings
- F-1 [major] (R-1) "a": no message
- F-2 [minor] (R-2) "b": wording
- F-3 [major] (R-1, R-2) "c": no limit

## Open questions
- Q-1: which message?

## Verdict
READY: no blocker
"""
MODEL = """## Test cases
### TC-1: a
### TC-2: b

## Coverage
R-1: TC-1, TC-2
R-2: UNCOVERED
"""
CHECK = """## Issues
- [medium] TC-1: weak -> assert the text
- [low] TC-2: name -> rename

## Traceability
- TC-1: covered - ok
- TC-2: partial - no message
"""


def test_counts_come_from_the_right_sections():
    rows = dict(count_rows({"review": REVIEW, "tasks": "## Tasks\n1. Ask (F-1)\n2. Fix (Q-1)", "test-model": MODEL, "autotests-review": CHECK}))
    assert rows["Review verdict"] == "READY"
    assert rows["Review findings"] == "3 (blocker 0, major 2, minor 1)" and rows["Open questions"] == "1" and rows["Tasks"] == "2"
    assert rows["Test cases"] == "2" and rows["Requirements covered"] == "1 of 2" and rows["Uncovered requirements"] == "R-2"
    assert rows["Autotest review issues"] == "2 (high 0, medium 1, low 1)"
    assert rows["Traceability of test cases"] == "2 (covered 1, partial 1, missing 0)"
    assert rows["Test files"] == NOT_PRODUCED  # an absent artifact is not a zero


def test_sections_with_none_count_as_zero():
    rows = dict(count_rows({"review": "## Findings\nNone\n\n## Open questions\nNone\n\n## Verdict\nREADY", "tasks": "## Tasks\nNone"}))
    assert rows["Review findings"].startswith("0 ") and rows["Open questions"] == "0" and rows["Tasks"] == "0"


def test_the_report_agent_gets_the_table_and_the_report_carries_it(tmp_path):
    class Recorder(FakeProvider):
        prompts: list[str] = []

        def complete(self, system, prompt, **kwargs):
            self.prompts.append(prompt)
            return super().complete(system, prompt, **kwargs)

    provider = Recorder()
    result = run_pipeline("Users can log in with email and password.", provider, tmp_path)
    outputs = {agent: path.read_text() for agent, path in result.artifacts.items() if agent != "report"}
    table = counts_table(outputs)
    assert table in provider.prompts[-1] and not any("Numbers of the run" in p for p in provider.prompts[:-1])
    assert f"## Numbers\nCounted by the program from the artifacts.\n\n{table}" in result.artifacts["report"].read_text()


def test_coverage_is_measured_against_the_requirements_not_the_answer():
    model = "## Test cases\n### TC-1: a\n\n## Coverage\nR-1: TC-1\n"
    text = "# Cart\nR-1. One.\n- **R-2.** Two, see R-9.\n3. R-3: three\n| R-4 | four |\n### R-5\nfive\n"
    rows = dict(count_rows({"test-model": model}, text))
    assert rows["Requirements covered"] == "1 of 5" and rows["Uncovered requirements"] == "R-2, R-3, R-4, R-5"
    assert dict(count_rows({"test-model": model}, "No numbers here."))["Requirements covered"] == "1 of 1"


def test_severities_are_counted_in_any_case():
    rows = dict(count_rows({"review": "## Findings\n- F-1 [Major] a\n- F-2 [BLOCKER] b\n", "autotests-review": "## Issues\n- [High] TC-1: x -> y\n"}))
    assert rows["Review findings"] == "2 (blocker 1, major 1, minor 0)"
    assert rows["Autotest review issues"] == "1 (high 1, medium 0, low 0)"


def test_a_requirement_the_text_does_not_have_is_not_counted_as_covered():
    model = MODEL.replace("R-2: UNCOVERED", "R-2: UNCOVERED\nR-9: TC-2")
    rows = dict(count_rows({"test-model": model}, "R-1: a\nR-2: b\nR-3: c"))
    assert rows["Requirements covered"] == "1 of 3" and rows["Uncovered requirements"] == "R-2, R-3" and rows["Unknown requirements"] == "R-9"
    assert "Unknown requirements" not in dict(count_rows({"test-model": MODEL}, "R-1: a\nR-2: b"))
    assert dict(count_rows({"test-model": model}, "Users sign in."))["Requirements covered"] == "2 of 3"  # no numbers in the text: the model gave them
    assert "Unknown requirements" not in dict(count_rows({"test-model": model}, "R-1: a\nR-2: b, the same as R-9"))
