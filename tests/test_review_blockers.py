from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.gates import needs_human

REVIEW = next(a for a in AGENTS if a.id == "review")


def test_a_blocker_finding_stops_the_run_whatever_the_verdict_says():
    text = "## Summary\ns\n\n## Findings\n- R-1 [blocker] \"a\" contradicts \"b\"\n\n## Open questions\nNone\n\n## Verdict\nREADY\n"
    assert "blocker" in needs_human(REVIEW, text)
    assert needs_human(REVIEW, text.replace("[blocker]", "[minor]")) is None


def test_an_unreadable_verdict_stops_the_run():
    assert "missing" in needs_human(REVIEW, "## Findings\nx\n\n## Verdict\nProbably fine\n")
    assert "missing" in needs_human(REVIEW, "## Findings\nx\n")
    assert needs_human(REVIEW, "## Findings\nx\n\n## Verdict\nREADY\n") is None
