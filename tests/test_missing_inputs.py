import json
import zipfile
import io

import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.autotests import MISSING_FILE, render_missing
from qa_agent_pipeline.contracts import missing_inputs
from qa_agent_pipeline.gates import HumanEscalation, check_gate
from qa_agent_pipeline.pipeline import file_sha256, run_pipeline
from qa_agent_pipeline.providers import FakeProvider

SPEC = next(a for a in AGENTS if a.id == "autotests")
FILES = """## Autotests
### tests/test_tc_1_login.py
```python
import pytest


def test_tc_1_login(app):
    \"\"\"TC-1: login. Covers: R-1\"\"\"
    assert app.dashboard_is_open(), "ok"
```
"""


def answer(missing):
    return FILES if missing is None else f"{FILES}\n## Missing inputs\n{missing}\n"


def problems(missing):
    return check_gate(SPEC, answer(missing)).issues


def test_none_in_any_spelling_is_a_valid_declaration():
    for text in ("none", "None.", "- none"):
        assert problems(text) == []
        assert missing_inputs(answer(text)) == []


def test_listed_gaps_are_parsed_with_all_dash_styles():
    text = "- base URL - TC-1, TC-2\n- test user \u2014 TC-1\n* selector of the sign-in button \u2013 all tests"
    assert problems(text) == []
    assert missing_inputs(answer(text)) == [
        ("base URL", "TC-1, TC-2"), ("test user", "TC-1"), ("selector of the sign-in button", "all tests"),
    ]


def test_a_missing_or_empty_section_breaks_the_contract():
    assert any("missing section '## Missing inputs'" in i for i in problems(None))
    assert any("is empty" in i for i in check_gate(SPEC, FILES + "\n## Missing inputs\n").issues)
    assert missing_inputs(answer(None)) is None


def test_malformed_lines_are_reported():
    assert any("Missing inputs" in i for i in problems("base URL is unknown"))
    assert any("Missing inputs" in i for i in problems("- base URL"))
    assert any("name the test cases" in i for i in problems("- base URL - somewhere in the login flow"))


def test_none_cannot_be_mixed_with_items():
    assert any("cannot be combined" in i for i in problems("none\n- base URL - TC-1"))


def test_missing_md_text_for_gaps_and_for_none():
    assert "nothing missing" in render_missing([]).lower()
    text = render_missing([("base URL", "TC-1"), ("a | b", "all")])
    assert "| 1 | base URL | TC-1 |" in text and "a / b" in text and "app.setting" in text


def test_pipeline_writes_missing_md_and_links_it_from_the_report(tmp_path):
    result = run_pipeline("Users can log in with email and password.", FakeProvider(), tmp_path)
    missing = (result.run_dir / "autotests" / MISSING_FILE).read_text()
    assert "base_url" in missing and "TC-2" in missing
    assert result.missing_inputs == 2
    report = (result.run_dir / "report.md").read_text()
    assert "## Missing inputs" in report and "2 item(s)" in report and "autotests/MISSING.md" in report
    meta = json.loads((result.run_dir / "run.json").read_text())
    assert meta["artifact_hashes"]["report.md"] == file_sha256(result.run_dir / "report.md")


class _Answers(FakeProvider):
    def __init__(self, *answers):
        super().__init__()
        self.answers = list(answers)

    def complete(self, system, prompt, *, max_tokens=4096):
        res = super().complete(system, prompt, max_tokens=max_tokens)
        if "agent_id: autotests\n" in system:
            return type(res)(self.answers.pop(0), "fake")
        return res


def test_none_writes_a_nothing_missing_file(tmp_path):
    result = run_pipeline("Users log in.", _Answers(answer("none")), tmp_path)
    assert "nothing missing" in (result.run_dir / "autotests" / MISSING_FILE).read_text().lower()
    assert result.missing_inputs == 0
    assert "None" in (result.run_dir / "report.md").read_text().split("## Missing inputs")[1]


def test_an_answer_without_the_section_is_retried_once(tmp_path):
    provider = _Answers(answer(None), answer("- base URL - TC-1"))
    result = run_pipeline("Users log in.", provider, tmp_path)
    assert result.missing_inputs == 1
    retry_prompt = next(p for s, p in provider.calls if "agent_id: autotests\n" in s and "failed the quality gate" in p)
    assert "Missing inputs" in retry_prompt


def test_two_answers_without_the_section_escalate_and_write_no_tests(tmp_path):
    with pytest.raises(HumanEscalation):
        run_pipeline("Users log in.", _Answers(answer(None), answer(None)), tmp_path)
    assert not list(tmp_path.rglob(MISSING_FILE))


def test_the_telegram_archive_contains_missing_md(tmp_path):
    from test_telegram import FakeTelegram, make_bot, send_and_run

    t = FakeTelegram()
    send_and_run(make_bot(tmp_path, t), t, {"text": "Users can log in with email and password."})
    archive = next(d for d in t.sent("sendDocument") if b"autotests.zip" in d)
    body = archive.split(b"\r\n\r\n", 2)[-1]
    start = body.index(b"PK")
    names = zipfile.ZipFile(io.BytesIO(body[start:body.rindex(b"PK") + 22])).namelist()
    assert MISSING_FILE in names and any(n.endswith(".py") for n in names)


def test_the_cli_reports_the_number_of_gaps(tmp_path, capsys):
    from qa_agent_pipeline.cli import main

    source = tmp_path / "req.md"
    source.write_text("Users can log in with email and password.", encoding="utf-8")
    assert main(["run", str(source), "--provider", "fake", "--out", str(tmp_path / "runs")]) == 0
    assert "Missing inputs for the generated tests: 2" in capsys.readouterr().out


def test_the_sample_run_matches_a_fresh_run_with_the_fake_provider(tmp_path):
    from pathlib import Path

    from qa_agent_pipeline.cli import main

    root = Path(__file__).resolve().parents[1] / "examples"
    assert main(["run", str(root / "requirements.md"), "--provider", "fake", "--out", str(tmp_path)]) == 0
    fresh = next(tmp_path.iterdir())
    sample = root / "sample-run"
    for path in sorted(p for p in fresh.rglob("*") if p.is_file()):
        rel = path.relative_to(fresh)
        assert (sample / rel).read_bytes() == path.read_bytes(), f"examples/sample-run/{rel} is stale: regenerate it"
    assert (sample / "autotests" / MISSING_FILE).is_file()
