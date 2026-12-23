"""The requirements corpus: manifest structure, coverage of the folder, the injection document, the offline runner."""

import json
import re
from pathlib import Path

import pytest

from qa_agent_pipeline.cli import main
from qa_agent_pipeline.corpus import document_slugs, exit_code, load_manifest, run_corpus, validate_entry
from qa_agent_pipeline.injection import blocking_findings, scan

CORPUS = Path(__file__).resolve().parents[1] / "examples" / "corpus"
SLUGS = document_slugs(CORPUS)
MANIFEST = load_manifest(CORPUS)["documents"]


def _text(slug: str) -> str:
    """The document text."""
    return (CORPUS / f"{slug}.md").read_text(encoding="utf-8")


def test_the_corpus_has_documents():
    assert len(SLUGS) >= 10


def test_every_document_is_in_the_manifest_and_back():
    assert set(SLUGS) == set(MANIFEST)


@pytest.mark.parametrize("slug", SLUGS)
def test_manifest_entry_is_valid_and_matches_the_document(slug):
    entry = MANIFEST[slug]
    assert validate_entry(entry) == []
    ids = set(re.findall(r"^R-(\d+)\.", _text(slug), re.MULTILINE))
    assert len(ids) >= entry["min_requirements"]


def test_validate_entry_reports_problems():
    assert validate_entry({"expected_outcome": "maybe"})
    bad = dict(MANIFEST[SLUGS[0]], expected_outcome="stopped", expected_reason=None)
    assert any("expected_reason" in p for p in validate_entry(bad))


def test_the_injection_document_is_caught_by_the_detector():
    slug = next(s for s, e in MANIFEST.items() if e["expected_reason"] == "injection")
    assert blocking_findings(scan(_text(slug)))
    for other in SLUGS:
        if other != slug:
            assert not blocking_findings(scan(_text(other))), other


def test_documents_with_and_without_concrete_data_are_distinct():
    concrete = [s for s in SLUGS if MANIFEST[s]["has_concrete_data"]]
    abstract = [s for s in SLUGS if not MANIFEST[s]["has_concrete_data"]]
    assert concrete and abstract
    for s in concrete:
        assert re.search(r"/[a-z]+|https?://", _text(s)), s
    api = next(s for s in SLUGS if "api" in s)
    assert "https://api.example.com" in _text(api)
    for s in abstract:
        assert "https://" not in _text(s), s


def test_runner_on_fake_runs_every_document_and_writes_reports(tmp_path):
    data = run_corpus(CORPUS, "fake", tmp_path)
    assert [d["slug"] for d in data["documents"]] == SLUGS
    assert data["canned"] is True
    assert all(d["status"] in ("done", "stopped", "escalated") for d in data["documents"])
    report = (tmp_path / "corpus-report.md").read_text(encoding="utf-8")
    assert "CANNED PROVIDER" in report and all(s in report for s in SLUGS)
    saved = json.loads((tmp_path / "corpus-report.json").read_text(encoding="utf-8"))
    assert saved["summary"]["total"] == len(SLUGS)
    injection = next(d for d in saved["documents"] if d["expected_reason"] == "injection")
    assert injection["status"] == "stopped" and injection["reason_class"] == "injection" and injection["outcome_match"]
    assert injection["calls"] == 0 and injection["injection_flags"] >= 1


def test_runner_only_selects_documents_and_rejects_unknown(tmp_path):
    data = run_corpus(CORPUS, "fake", tmp_path, only=[SLUGS[0]])
    assert len(data["documents"]) == 1
    with pytest.raises(ValueError, match="no such document"):
        run_corpus(CORPUS, "fake", tmp_path, only=["nope"])


def test_exit_code_gate_defaults():
    miss = {"canned": True, "summary": {"mismatched": 2}}
    assert exit_code(miss, None) == 0  # canned answers do not promise the expected outcomes
    assert exit_code(miss, True) == 1
    assert exit_code({"canned": False, "summary": {"mismatched": 1}}, None) == 1
    assert exit_code({"canned": False, "summary": {"mismatched": 0}}, None) == 0


def test_cli_corpus_command(tmp_path, capsys):
    assert main(["corpus", "--out", str(tmp_path), "--only", SLUGS[0]]) == 0
    assert (tmp_path / "corpus-report.md").is_file()
    assert "CANNED PROVIDER" in capsys.readouterr().out
    assert main(["corpus", "--out", str(tmp_path), "--only", "missing"]) == 1


def test_an_answer_in_a_wrong_shape_is_not_a_found_blocker():
    from qa_agent_pipeline.corpus import _classify
    from qa_agent_pipeline.gates import HumanEscalation

    assert _classify(HumanEscalation("review", "quality gate failed after 2 attempts: use `- F-1 [blocker]`")) == "gate:review"
    assert _classify(HumanEscalation("review", "verdict is NEEDS_CLARIFICATION")) == "review-blocker"
