import re
from importlib import resources
from pathlib import Path

import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.defs import SKILL_SECTIONS, load_agent, load_skill, parse_definition, skill_sections

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIRS = sorted(p.name for p in (ROOT / "src/qa_agent_pipeline/skills").iterdir() if p.is_dir())


def test_every_agent_has_a_definition_and_an_existing_skill():
    for spec in AGENTS:
        agent = load_agent(spec.id)
        assert agent.meta["id"] == spec.id and agent.meta["artifact"] == spec.artifact
        assert agent.meta["skill"] in SKILL_DIRS and agent.meta["title"] and agent.body
    assert load_agent("orchestrator").meta["skill"] == "orchestration"


def test_the_three_core_agents_use_the_names_of_the_task():
    titles = {spec.id: load_agent(spec.id).meta["title"] for spec in AGENTS}
    assert titles["review"] == "Requirement review agent"
    assert titles["tasks"] == "Task management agent"
    assert titles["test-model"] == "Test design agent"


@pytest.mark.parametrize("name", SKILL_DIRS)
def test_a_skill_has_frontmatter_and_all_its_sections_in_order(name):
    skill = load_skill(name)
    assert skill.meta["name"] == name and len(skill.meta["description"]) > 40
    sections = skill_sections(skill)
    assert tuple(sections) == SKILL_SECTIONS
    assert all(sections.values())


def test_every_skill_is_used_by_an_agent():
    used = {load_agent(spec.id).meta["skill"] for spec in AGENTS} | {"orchestration"}
    assert set(SKILL_DIRS) == used


def test_the_headings_the_gate_requires_are_part_of_the_skill_contract():
    for spec in AGENTS:
        contract = skill_sections(load_skill(load_agent(spec.id).meta["skill"]))["Output contract"]
        for heading in spec.required_headings:
            assert f"## {heading}" in contract, f"{spec.id}: '## {heading}' is not in the skill's output contract"
        if spec.blocking_heading:
            assert "READY" in contract and "NEEDS_CLARIFICATION" in contract


def test_the_orchestration_skill_lists_the_agents_in_the_order_the_pipeline_runs_them():
    algorithm = skill_sections(load_skill("orchestration"))["Algorithm"]
    line = next(ln for ln in algorithm.splitlines() if "strictly in this order" in ln)
    assert re.findall(r"[a-z-]+", line.split(":", 1)[1]) == [spec.id for spec in AGENTS]


def test_the_system_prompt_is_the_agent_role_plus_its_skill():
    for spec in AGENTS:
        prompt = spec.system_prompt()
        assert prompt.startswith(f"agent_id: {spec.id}\n")
        assert load_agent(spec.id).body in prompt and "## Injection defence" in prompt and "## Done when" in prompt


def test_definitions_are_packaged_with_the_library():
    text = (ROOT / "pyproject.toml").read_text()
    assert "skills/*/SKILL.md" in text and "agent_defs/*.md" in text
    assert resources.files("qa_agent_pipeline").joinpath("skills/requirement-review/SKILL.md").is_file()


def test_a_definition_without_frontmatter_is_rejected():
    with pytest.raises(ValueError):
        parse_definition("no frontmatter here")
    with pytest.raises(ValueError):
        parse_definition("---\nnot a pair\n---\nbody")


def test_the_test_automation_skill_names_exactly_what_the_validator_enforces():
    from qa_agent_pipeline import autotests

    limits = skill_sections(load_skill("test-automation"))["Limits"]
    imports_line = next(ln for ln in limits.splitlines() if ln.startswith("- Import only:"))
    assert set(re.findall(r"[a-z]+", imports_line.split(":", 1)[1])) == set(autotests.ALLOWED_IMPORTS)
    for name in sorted(autotests.DENIED_NAMES | autotests.DENIED_ATTRIBUTES):
        assert name in limits, f"the skill does not tell the agent that '{name}' is refused"
    for dunder in autotests.ALLOWED_DUNDERS:
        assert dunder in limits
    assert "not a sandbox" in limits
