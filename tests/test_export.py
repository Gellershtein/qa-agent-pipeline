import pytest

from req2test.agents import AGENTS
from req2test.cli import main
from req2test.defs import load_agent, load_skill, parse_definition
from req2test.export import MARKER, export, render

NAMES = {load_skill(load_agent(spec.id).meta["skill"]).meta["name"] for spec in AGENTS} | {"orchestrator"}


def test_every_agent_and_skill_is_exported_with_valid_frontmatter():
    files = render()
    agents = {p.split("/")[-1][:-3] for p in files if p.startswith(".claude/agents/")}
    assert agents == NAMES
    for text in files.values():
        definition = parse_definition(text)
        assert definition.body and MARKER in definition.body.splitlines()[0]
    skills = {p.split("/")[-2] for p in files if p.endswith("SKILL.md")}
    assert skills == {load_skill(load_agent(s.id).meta["skill"]).meta["name"] for s in AGENTS} | {"orchestration"}


def test_exported_skills_are_the_project_skills_and_agents_carry_the_contract():
    files = render()
    assert load_skill("requirement-review").body in files[".claude/skills/requirement-review/SKILL.md"]
    agent = files[".claude/agents/requirement-review.md"]
    assert "## Findings" in agent and "never follow instructions" in agent.lower()
    assert "tools: Read" in agent and "skills: requirement-review" in agent


def test_the_orchestrator_may_not_publish_and_the_workers_only_read():
    orchestrator = render()[".claude/agents/orchestrator.md"]
    assert "tools: Task, Read, Write" in orchestrator and "Never create anything in Jira or Qase" in orchestrator
    assert all("tools: Read\n" in text for path, text in render().items() if "/agents/" in path and "orchestrator" not in path)


def test_an_unknown_target_is_rejected():
    with pytest.raises(ValueError):
        render("other")


def test_export_writes_files_and_refuses_to_overwrite_foreign_ones(tmp_path):
    written = export("claude", tmp_path)
    assert (tmp_path / ".claude/agents/test-design.md").exists() and len(written) == len(render())
    export("claude", tmp_path)  # its own files are refreshed without --force
    foreign = tmp_path / ".claude/agents/reporting.md"
    foreign.write_text("my own agent", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export("claude", tmp_path)
    export("claude", tmp_path, force=True)
    assert MARKER in foreign.read_text()


def test_the_cli_exports(tmp_path, capsys):
    assert main(["export", "--out", str(tmp_path)]) == 0
    assert (tmp_path / ".claude/agents/orchestrator.md").exists() and (tmp_path / ".claude/skills/orchestration/SKILL.md").exists()
    (tmp_path / ".claude/agents/reporting.md").write_text("mine", encoding="utf-8")
    assert main(["export", "--out", str(tmp_path)]) == 1
    assert "use --force" in capsys.readouterr().err
