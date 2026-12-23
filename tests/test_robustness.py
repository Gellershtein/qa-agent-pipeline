import json

import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.autotests import extract_files
from qa_agent_pipeline.cli import main
from qa_agent_pipeline.connectors.errors import ConfigError
from qa_agent_pipeline.defs import parse_definition
from qa_agent_pipeline.gates import HumanEscalation, check_gate, needs_human
from qa_agent_pipeline.md import sections
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider, LLMProvider, LLMResponse
from qa_agent_pipeline.publish import PublishBlocked, publish_run

SPEC = {a.id: a for a in AGENTS}
FAKE = FakeProvider()


def canned(agent_id):
    return FAKE.complete(f"agent_id: {agent_id}\n", "").text


def issues(agent_id, text):
    return check_gate(SPEC[agent_id], text).issues


# --- run folder and run.json -------------------------------------------------

def test_two_runs_in_one_second_get_different_folders(tmp_path):
    a = run_pipeline("Users can log in.", FakeProvider(), tmp_path).run_dir
    b = run_pipeline("Users can log in.", FakeProvider(), tmp_path).run_dir
    c = run_pipeline("Users can log in.", FakeProvider(), tmp_path).run_dir
    assert len({a, b, c}) == 3
    for run in (a, b, c):
        assert json.loads((run / "run.json").read_text())["status"] == "done"


class Boom(FakeProvider):
    def complete(self, system, prompt, *, max_tokens=4096):
        if "agent_id: tasks\n" in system:
            raise ConfigError("no key")
        return super().complete(system, prompt, max_tokens=max_tokens)


def test_an_exception_leaves_run_json_with_status_error_and_publish_refuses_it(tmp_path):
    with pytest.raises(ConfigError):
        run_pipeline("Users can log in.", Boom(), tmp_path)
    run = next(tmp_path.iterdir())
    meta = json.loads((run / "run.json").read_text())
    assert meta["status"] == "error" and "no key" in meta["reason"]
    with pytest.raises(PublishBlocked, match="error"):
        publish_run(run, ("jira",))


def test_an_oversized_context_also_records_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("R2T_MAX_CONTEXT_CHARS", "10")
    with pytest.raises(Exception):
        run_pipeline("Users can log in.", FakeProvider(), tmp_path)
    run = next(tmp_path.iterdir())
    assert json.loads((run / "run.json").read_text())["status"] == "error"


class BadReview(LLMProvider):
    name = "bad"

    def complete(self, system, prompt, *, max_tokens=4096):
        n = getattr(self, "n", 0) + 1
        self.n = n
        return LLMResponse(f"attempt {n}", "bad")


def test_the_last_rejected_answer_is_saved_but_not_hashed(tmp_path):
    with pytest.raises(HumanEscalation):
        run_pipeline("Users can log in.", BadReview(), tmp_path)
    run = next(tmp_path.iterdir())
    assert (run / "review.rejected.md").read_text().strip() == "attempt 2"
    meta = json.loads((run / "run.json").read_text())
    assert meta["status"] == "escalated" and "review.rejected.md" not in meta["artifact_hashes"]
    assert not (run / "review.md").exists()


# --- test-model contract -----------------------------------------------------

def many_cases(n):
    cases = "\n".join(
        f"### TC-{i}: case {i}\n- Priority: high\n- Level: system\n- Type: functional\n- Technique: equivalence partitioning\n- Steps:\n  1. do\n- Expected: ok\n- Postconditions: none\n- Covers: R-1\n" for i in range(1, n + 1)
    )
    ids = ", ".join(f"TC-{i}" for i in range(1, n + 1))
    return f"## Test model\nx\n\n## Test cases\n{cases}\n## Coverage\nR-1: {ids}\n"


def test_too_many_cases_is_a_gate_problem_not_an_exception():
    found = issues("test-model", many_cases(101))
    assert found and any("limit" in i for i in found)
    assert not issues("test-model", many_cases(100))


def test_the_case_limit_still_holds_at_publish_time():
    from qa_agent_pipeline.connectors.parse import parse_test_cases

    with pytest.raises(ConfigError):
        parse_test_cases(many_cases(101))


TWO = """## Test model
x

## Test cases
### TC-1: a
- Priority: high
- Level: system
- Type: functional
- Technique: equivalence partitioning
- Steps:
  1. do
- Expected: ok
- Postconditions: none
- Covers: R-1, R-2

### TC-2: b
- Priority: high
- Level: system
- Type: functional
- Technique: equivalence partitioning
- Steps:
  1. do
- Expected: ok
- Postconditions: none
- Covers: R-1

## Coverage
"""


def test_repeated_coverage_lines_for_one_requirement_are_added_up():
    assert not issues("test-model", TWO + "R-1: TC-1\nR-1: TC-2\nR-2: TC-1\n")


def test_coverage_with_unknown_cases_or_wrong_pairs_is_reported():
    found = issues("test-model", TWO + "R-1: TC-1, TC-2, TC-9\nR-2: TC-1\n")
    assert any("TC-9" in i for i in found)
    found = issues("test-model", TWO + "R-1: TC-1, TC-2\nR-2: TC-1, TC-2\n")
    assert any("R-2 lists TC-2" in i for i in found)


def test_a_requirement_used_in_covers_needs_a_coverage_line():
    assert any("R-2" in i and "no line" in i for i in issues("test-model", TWO + "R-1: TC-1, TC-2\n"))


def test_uncovered_next_to_a_case_is_a_contradiction():
    assert issues("test-model", TWO + "R-1: UNCOVERED\nR-1: TC-1, TC-2\nR-2: TC-1\n")


# --- headings, fences, formats ----------------------------------------------

def test_a_heading_inside_a_code_fence_is_not_a_section():
    text = "## Autotests\n```python\n## comment\nx = 1\n```\nafter\n"
    assert list(sections(text)) == ["autotests"] and "after" in sections(text)["autotests"]


def test_a_duplicated_required_heading_is_a_gate_problem():
    text = canned("review") + "\n## Verdict\nNEEDS_CLARIFICATION\n"
    assert any("more than once" in i for i in issues("review", text))


def test_verdict_with_extra_text_is_accepted_and_the_first_word_decides():
    base = canned("review")
    assert not issues("review", base.replace("## Verdict\nREADY", "## Verdict\nREADY - no blockers found"))
    spec = SPEC["review"]
    unclear = base.replace("[major]", "[blocker]").replace("## Verdict\nREADY", "## Verdict\nNEEDS_CLARIFICATION, see Q-1")
    assert not issues("review", unclear) and needs_human(spec, unclear)
    assert issues("review", base.replace("## Verdict\nREADY", "## Verdict\nNot READY"))


def test_traceability_accepts_a_long_dash():
    base = canned("autotests-review")
    assert "TC-1: covered - " in base or " - " in base
    dashed = base.replace(" - ", " \u2014 ")
    assert not issues("autotests-review", dashed)


def test_tasks_none_is_case_insensitive():
    text = "## Tasks\nnone\n"
    assert not issues("tasks", text)


def test_open_questions_in_the_wrong_shape_and_duplicate_ids_are_reported():
    base = canned("review")
    assert any("Open questions" in i for i in issues("review", base.replace("- Q-1:", "1. Q-1:")))
    dup = base.replace("## Verdict", "- Q-1: the same id again\n\n## Verdict")
    assert any("unique" in i for i in issues("review", dup))


# --- CRLF and fences ---------------------------------------------------------

def test_a_definition_with_crlf_line_endings_parses():
    d = parse_definition("---\r\nname: a\r\nrole: b\r\n---\r\nBody\r\n")
    assert d.meta == {"name": "a", "role": "b"} and d.body.strip() == "Body"


def test_autotest_files_parse_with_crlf_and_a_titled_fence():
    text = "## Autotests\r\n### tests/test_tc_1_a.py\r\n```python title=\"x\"\r\ndef test_tc_1_a():\r\n    assert 1\r\n```\r\n"
    assert list(extract_files(text)) == ["tests/test_tc_1_a.py"]


# --- CLI ---------------------------------------------------------------------

@pytest.fixture
def stub_publish(monkeypatch):
    calls = []

    def fake(run_dir, targets, **kw):
        calls.append((targets, kw["apply"]))
        return {t: [] for t in targets}

    monkeypatch.setattr("qa_agent_pipeline.cli.publish_run", fake)
    return calls


@pytest.mark.parametrize("order, expected", [
    (["{r}", "--publish"], ("jira", "qase")),
    (["--publish", "{r}"], ("jira", "qase")),
    (["{r}", "--publish", "jira"], ("jira",)),
    (["{r}", "--publish", "qase", "jira"], ("qase", "jira")),
    (["--publish", "jira", "{r}"], ("jira",)),
])
def test_publish_flag_works_before_and_after_the_source(tmp_path, stub_publish, order, expected):
    req = tmp_path / "r.md"
    req.write_text("Users can log in.", encoding="utf-8")
    args = [a.format(r=req) for a in order]
    assert main(["run", *args, "--provider", "fake", "--out", str(tmp_path / "runs")]) == 0
    assert stub_publish == [(expected, False)]


def test_usage_errors_exit_with_1_not_2(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["run", "--provider", "nope", "x.md"])
    assert exc.value.code == 1
    with pytest.raises(SystemExit) as exc:
        main(["run", "a.md", "--publish", "jira", "b.md"])
    assert exc.value.code == 1


def test_bot_returns_0_when_it_stops(monkeypatch):
    class StubBot:
        @classmethod
        def from_env(cls, provider):
            return cls()

        def prepare(self):
            return "demo_bot"

        def run_forever(self):
            return None

    monkeypatch.setattr("qa_agent_pipeline.telegram_bot.Bot", StubBot)
    monkeypatch.setattr("qa_agent_pipeline.cli.get_provider", lambda name=None: FakeProvider())
    assert main(["bot"]) == 0


def test_eval_reports_api_errors_with_exit_1(monkeypatch, capsys):
    from qa_agent_pipeline.connectors import ApiError

    def boom(*a, **k):
        raise ApiError("down")

    monkeypatch.setattr("qa_agent_pipeline.evals.load_cases", boom)
    assert main(["eval"]) == 1 and "down" in capsys.readouterr().err
