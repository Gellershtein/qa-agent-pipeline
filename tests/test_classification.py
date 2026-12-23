"""Every test case has a priority, a level, a type and a design technique, and they reach the report and Qase."""
import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.connectors.parse import CLASSIFICATION, parse_test_cases
from qa_agent_pipeline.connectors.qase import QaseManagement
from qa_agent_pipeline.connectors.qase_mcp import build_prompt
from qa_agent_pipeline.counts import count_rows
from qa_agent_pipeline.gates import check_gate
from qa_agent_pipeline.providers import FakeProvider

SPEC = next(a for a in AGENTS if a.id == "test-model")
MODEL = FakeProvider().complete("agent_id: test-model", "").text


def test_the_classified_cases_pass_the_gate_in_any_letter_case():
    assert check_gate(SPEC, MODEL).passed
    assert check_gate(SPEC, MODEL.replace("Priority: high", "Priority: High").replace("Technique: use case", "Technique: Use case.")).passed


@pytest.mark.parametrize("field", list(CLASSIFICATION))
def test_a_missing_or_unknown_value_is_sent_back(field):
    lines = MODEL.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith(f"- {field.capitalize()}:"))
    for broken in (lines[:at] + lines[at + 1:], [*lines[:at], f"- {field.capitalize()}: something else", *lines[at + 1:]]):
        issues = check_gate(SPEC, "\n".join(broken)).issues
        assert any(i.startswith(f"TC-1: the line `- {field.capitalize()}:` is missing or") for i in issues)


def test_the_classification_reaches_qase_in_both_modes():
    first, second = parse_test_cases(MODEL)
    payload = QaseManagement.payload_for(first)
    assert payload["priority"] == 1 and payload["type"] == 8 and payload["tags"] == ["qa-agent-pipeline", "R-3", "acceptance", "use case"]
    assert QaseManagement.payload_for(second)["priority"] == 2
    prompt = build_prompt("DEMO", [first])
    assert "priority: high" in prompt and "type: functional" in prompt and "tags: qa-agent-pipeline, R-3, acceptance, use case" in prompt


def test_the_report_counts_cases_by_the_classification():
    rows = dict(count_rows({"test-model": MODEL}))
    assert rows["Test cases by priority"] == "high 1, medium 1"
    assert rows["Test cases by level"] == "system 1, acceptance 1"
    assert rows["Test cases by technique"] == "equivalence partitioning 1, use case 1"


def test_a_technique_in_the_type_line_is_sent_back_with_both_lines_named():
    text = MODEL.replace("- Type: functional\n- Technique: use case\n", "- Type: use case\n")
    assert text != MODEL
    issues = check_gate(SPEC, text).issues
    assert any("`- Type:`" in i for i in issues) and any("`- Technique:`" in i for i in issues)
