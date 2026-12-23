from qa_agent_pipeline.agents import AGENTS


def test_agent_ids_and_artifact_names_are_unique():
    ids = [a.id for a in AGENTS]
    files = [a.artifact for a in AGENTS]
    assert len(set(ids)) == len(ids) and len(set(files)) == len(files)


def test_every_agent_has_a_prompt_that_names_it():
    for agent in AGENTS:
        prompt = agent.system_prompt()
        assert prompt.startswith(f"agent_id: {agent.id}\n") and len(prompt) > 200
