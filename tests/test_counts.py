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
