"""Every test case says what to clean up after it, and the cleanup reaches the test management system."""
import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.connectors.parse import parse_test_cases
from qa_agent_pipeline.connectors.qase import QaseManagement
from qa_agent_pipeline.connectors.qase_mcp import build_prompt
from qa_agent_pipeline.gates import check_gate

SPEC = next(a for a in AGENTS if a.id == "test-model")


def model(postconditions):
    return (
        "## Test model\nx\n\n## Test cases\n### TC-1: Account is locked after 5 wrong passwords\n- Priority: high\n- Level: system\n- Type: functional\n- Technique: equivalence partitioning\n- Preconditions: account exists\n- Steps:\n"
        f"  1. Enter a wrong password 5 times\n- Expected: the account is locked\n{postconditions}- Covers: R-1\n\n## Coverage\nR-1: TC-1\n"
    )


CLEANUP = "- Postconditions: unlock the test account\n"


@pytest.mark.parametrize("line", [CLEANUP, "- Postconditions: none\n", "- Postconditions:\n  - unlock the account\n  - sign out\n"])
def test_a_case_with_postconditions_or_none_passes_the_gate(line):
    assert check_gate(SPEC, model(line)).passed


@pytest.mark.parametrize("line", ["", "- Postconditions:\n"])
def test_a_case_without_postconditions_is_sent_back(line):
    assert any("TC-1: missing or empty 'Postconditions'" in i for i in check_gate(SPEC, model(line)).issues)


def test_the_cleanup_reaches_qase_in_both_modes():
    case = parse_test_cases(model(CLEANUP))[0]
    assert case.expected == "the account is locked" and case.covers == ("R-1",)
    assert QaseManagement.payload_for(case)["postconditions"] == "unlock the test account"
    assert "postconditions: unlock the test account" in build_prompt("DEMO", [case])


def test_an_explicit_none_is_published_as_empty():
    case = parse_test_cases(model("- Postconditions: None.\n"))[0]
    assert QaseManagement.payload_for(case)["postconditions"] == "" and "postconditions: (none)" in build_prompt("DEMO", [case])
