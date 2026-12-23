from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.gates import check_gate


def test_gate_flags_missing_and_empty_sections():
    spec = AGENTS[2]
    res = check_gate(spec, "## Test model\nx\n\n## Test cases\n")
    assert not res.passed
    assert any("Test cases" in i for i in res.issues)
    assert any("Coverage" in i for i in res.issues)


def test_gate_rejects_unparseable_tasks_and_cases():
    tasks_spec, model_spec = AGENTS[1], AGENTS[2]
    assert not check_gate(tasks_spec, "## Tasks\njust prose without a list\n").passed
    assert check_gate(tasks_spec, "## Tasks\nNone\n").passed
    bad = "## Test model\nx\n\n## Test cases\n- TC-1: a bullet, not a block\n\n## Coverage\nx\n"
    assert not check_gate(model_spec, bad).passed
