import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.gates import HumanEscalation
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider, LLMResponse


def test_pipeline_writes_all_artifacts(tmp_path):
    result = run_pipeline("Users can log in with email and password.", FakeProvider(), tmp_path)
    for spec in AGENTS:
        assert (result.run_dir / spec.artifact).read_text().strip()
    assert '"status": "done"' in (result.run_dir / "run.json").read_text()


def test_later_agents_see_earlier_output(tmp_path):
    provider = FakeProvider()
    run_pipeline("req", provider, tmp_path)
    assert "Requirements are mostly clear" in provider.calls[-1][1]


class _BadThenGood(FakeProvider):
    def __init__(self):
        super().__init__()
        self.n = 0

    def complete(self, system, prompt, *, max_tokens=4096):
        self.n += 1
        if self.n == 1:
            return LLMResponse("no sections here", "fake")
        return super().complete(system, prompt, max_tokens=max_tokens)


def test_gate_failure_is_retried_once(tmp_path):
    result = run_pipeline("req", _BadThenGood(), tmp_path)
    assert (result.run_dir / "review.md").exists()


class _AlwaysBad(FakeProvider):
    def complete(self, system, prompt, *, max_tokens=4096):
        return LLMResponse("nope", "fake")


def test_persistent_gate_failure_escalates(tmp_path):
    with pytest.raises(HumanEscalation):
        run_pipeline("req", _AlwaysBad(), tmp_path)


class _Unclear(FakeProvider):
    def complete(self, system, prompt, *, max_tokens=4096):
        res = super().complete(system, prompt, max_tokens=max_tokens)
        return LLMResponse(res.text.replace("READY", "NEEDS_CLARIFICATION"), "fake")


def test_needs_clarification_stops_for_a_human(tmp_path):
    with pytest.raises(HumanEscalation) as exc:
        run_pipeline("req", _Unclear(), tmp_path)
    assert exc.value.step == "review"
    assert '"status": "escalated"' in next(tmp_path.glob("*/run.json")).read_text()


def test_stop_after_ends_the_run_early_and_validates_the_agent(tmp_path):
    provider = FakeProvider()
    result = run_pipeline("Users can log in.", provider, tmp_path, stop_after="review")
    assert list(result.artifacts) == ["review"] and len(provider.calls) == 1
    assert '"status": "done"' in (result.run_dir / "run.json").read_text()
    with pytest.raises(ValueError, match="unknown agent"):
        run_pipeline("x", provider, tmp_path, stop_after="nope")


def test_the_source_of_a_run_is_in_the_folder_name_and_in_run_json(tmp_path):
    import json

    import pytest

    from qa_agent_pipeline.cli import main

    source = tmp_path / "req.md"
    source.write_text("Users can log in with email and password.", encoding="utf-8")
    assert main(["run", str(source), "--provider", "fake", "--out", str(tmp_path / "runs")]) == 0
    run = next((tmp_path / "runs").iterdir())
    assert run.name.endswith("-cli") and json.loads((run / "run.json").read_text())["source"] == "cli"
    with pytest.raises(ValueError):
        run_pipeline("Users can log in.", FakeProvider(), tmp_path / "other", source="../x")
