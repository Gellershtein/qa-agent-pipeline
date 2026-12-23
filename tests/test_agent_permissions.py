"""Every agent states what it may and must not do, and the gate refuses the work of another role."""
import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.defs import load_agent
from qa_agent_pipeline.export import render
from qa_agent_pipeline.gates import ROLE_SECTIONS, check_gate
from qa_agent_pipeline.providers.fake import _CANNED as CANNED

ROLES = [spec.id for spec in AGENTS]


@pytest.mark.parametrize("agent_id", [*ROLES, "orchestrator"])
def test_every_role_file_has_permissions(agent_id):
    text = load_agent(agent_id).body.split("## Permissions\n", 1)[1]
    may, rest = text.split("\nMust not:\n", 1)
    must_not, hands_over = rest.split("\nHands over when ", 1)
    assert may.startswith("May:\n- ") and must_not.count("- ") >= 3 and hands_over.strip()


@pytest.mark.parametrize("spec", AGENTS, ids=ROLES)
def test_the_permissions_reach_the_prompt_and_the_export(spec):
    permissions = load_agent(spec.id).body.split("## Permissions\n", 1)[1]
    assert permissions in spec.system_prompt()
    assert any(permissions in text for path, text in render().items() if "/agents/" in path)


@pytest.mark.parametrize("spec", AGENTS, ids=ROLES)
def test_the_gate_refuses_the_work_of_another_role(spec):
    assert check_gate(spec, CANNED[spec.id]).passed
    for heading, owner in ROLE_SECTIONS.items():
        if owner != spec.id:
            issues = check_gate(spec, f"{CANNED[spec.id]}\n## {heading}\nREADY\n").issues
            assert any(f"'## {heading}' is the work of the {owner} agent" in issue for issue in issues)
