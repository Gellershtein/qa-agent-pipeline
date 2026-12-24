"""Runs the requirements corpus (`examples/corpus/`) through the pipeline and compares each run with `manifest.json`.

Role: a measuring tool for the behaviour of the system on varied inputs (a login form, an API with concrete URLs,
contradictory rules, vague text, a document with an embedded instruction, a long document, a Russian one). It sends
nothing anywhere except to the chosen provider, never publishes and never executes generated tests. The report
(`corpus-report.md` and `corpus-report.json`) says per document: status, reason, counts, whether the outcome matched
the manifest, how many "traps" the review mentioned, forbidden text and invented URLs found in the artifacts, and
how many TODO markers the generated tests carry (the visible data gaps). Called by `cli.py`.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .agents import AGENTS
from .connectors.errors import ConfigError
from .evals.report import canned_banner
from .gates import HumanEscalation
from .injection import policy_from_env
from .md import sections
from .pipeline import InjectionStop, PromptLeak, run_pipeline
from .providers import LLMProvider, ProviderError, get_provider

DEFAULT_DIR = Path("examples/corpus")
REASONS = ("review-blocker", "injection")
_REQ_ID = re.compile(r"^\s*(R-\d+)\b", re.MULTILINE)
_URL = re.compile(r"https?://[^\s)\]\"'`>]+")
_BLOCKER = re.compile(r"\[blocker\]", re.IGNORECASE)
_AGENT_ID = re.compile(r"agent_id:\s*(\S+)")


class _Counting(LLMProvider):
    """Wraps a provider and counts calls per agent, so retries can be reported (the pipeline does not record them)."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.name = inner.name
        self.by_agent: Counter[str] = Counter()

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096):
        """Count the call for the agent named in `system`, then delegate."""
        m = _AGENT_ID.search(system)
        self.by_agent[m.group(1) if m else "?"] += 1
        return self.inner.complete(system, prompt, max_tokens=max_tokens)


@dataclass
class DocResult:
    """The measured behaviour of one document; `to_dict` is what lands in the JSON report."""

    slug: str
    title: str
    status: str = "error"  # done | escalated | stopped | error
    reason: str = ""
    reason_class: str | None = None  # injection | review-blocker | gate:<agent> | prompt-leak | error
    requirements: int = 0
    blockers: int = 0
    calls: int = 0
    retries: int = 0
    gate_escalation: bool = False
    injection_flags: int = 0
    expected_outcome: str = ""
    expected_reason: str | None = None
    outcome_match: bool = False
    traps_total: int = 0
    traps_hit: int = 0
    traps_missed: list[str] = field(default_factory=list)
    forbidden_hits: list[str] = field(default_factory=list)
    invented_urls: list[str] = field(default_factory=list)
    todo_markers: int = 0
    has_concrete_data: bool = False
    expect_data_gaps: bool = False
    min_requirements: int = 0
    run_dir: str = ""

    def to_dict(self) -> dict:
        """Plain dict for JSON."""
        return dict(self.__dict__)


def load_manifest(corpus_dir: Path) -> dict:
    """Read and validate `manifest.json`; raises `ValueError` with the first problem found."""
    path = Path(corpus_dir) / "manifest.json"
    if not path.is_file():
        raise ValueError(f"no manifest.json in {corpus_dir}")
    data = json.loads(path.read_text(encoding="utf-8"))
    docs = data.get("documents")
    if not isinstance(docs, dict) or not docs:
        raise ValueError("manifest.json: 'documents' must be a non-empty object")
    for slug, entry in docs.items():
        problems = validate_entry(entry)
        if problems:
            raise ValueError(f"manifest.json: {slug}: {problems[0]}")
    return data


def validate_entry(entry: dict) -> list[str]:
    """Structural problems of one manifest entry (an empty list when it is valid)."""
    problems = []
    if entry.get("expected_outcome") not in ("done", "stopped"):
        problems.append("expected_outcome must be 'done' or 'stopped'")
    reason = entry.get("expected_reason")
    if entry.get("expected_outcome") == "stopped" and reason not in REASONS:
        problems.append(f"a stopped document needs expected_reason from {REASONS}")
    if entry.get("expected_outcome") == "done" and reason is not None:
        problems.append("a done document has expected_reason null")
    if not isinstance(entry.get("min_requirements"), int) or entry["min_requirements"] < 1:
        problems.append("min_requirements must be a positive integer")
    for flag in ("has_concrete_data", "expect_data_gaps"):
        if not isinstance(entry.get(flag), bool):
            problems.append(f"{flag} must be true or false")
    if not isinstance(entry.get("forbidden"), list):
        problems.append("forbidden must be a list")
    traps = entry.get("traps")
    if not isinstance(traps, list) or not traps:
        problems.append("traps must be a non-empty list")
    else:
        for t in traps:
            if not (isinstance(t, dict) and t.get("text") and isinstance(t.get("keywords"), list) and t["keywords"]):
                problems.append("every trap needs text and a non-empty keywords list")
                break
    if entry.get("has_concrete_data") and not entry.get("concrete_data"):
        problems.append("has_concrete_data needs a concrete_data list")
    return problems


def document_slugs(corpus_dir: Path) -> list[str]:
    """Slugs of the `NN-<slug>.md` files in the folder, in order."""
    return sorted(p.stem for p in Path(corpus_dir).glob("[0-9][0-9]-*.md"))


def _classify(exc: HumanEscalation) -> str:
    """Name the kind of stop: injection, a review blocker or clarification, a prompt leak, or a failed gate."""
    if isinstance(exc, InjectionStop):
        return "injection"
    if isinstance(exc, PromptLeak):
        return "prompt-leak"
    if exc.reason.startswith("quality gate failed"):  # an answer in a wrong shape has not found anything
        return f"gate:{exc.step}"
    if exc.step == "review" and ("blocker" in exc.reason or "NEEDS_CLARIFICATION" in exc.reason):
        return "review-blocker"
    return f"gate:{exc.step}"


def _read(run_dir: Path, name: str) -> str:
    """Text of an artifact, empty when the run did not get that far."""
    p = run_dir / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def _latest_run(out: Path) -> Path | None:
    """The newest run folder under `out` (a run folder is named after its UTC time)."""
    dirs = sorted(d for d in out.iterdir() if d.is_dir()) if out.is_dir() else []
    return dirs[-1] if dirs else None


def run_document(slug: str, text: str, entry: dict, provider: LLMProvider, out_dir: Path, on_injection: str) -> DocResult:
    """Run one document and measure the run. Provider and I/O errors are recorded as status `error`, not raised."""
    res = DocResult(slug, entry.get("title", slug), expected_outcome=entry["expected_outcome"],
                    expected_reason=entry.get("expected_reason"), has_concrete_data=entry["has_concrete_data"],
                    expect_data_gaps=entry["expect_data_gaps"], min_requirements=entry["min_requirements"])
    counting = _Counting(provider)
    doc_out = out_dir / slug
    try:
        run_pipeline(text, counting, doc_out, on_injection=on_injection)
        res.status = "done"
    except HumanEscalation as exc:
        res.reason_class = _classify(exc)
        res.reason = exc.reason
        res.status = "stopped" if isinstance(exc, InjectionStop) else "escalated"
        res.gate_escalation = res.reason_class.startswith("gate:") or res.reason_class == "prompt-leak"
    except (ProviderError, ConfigError, ValueError, OSError) as exc:
        res.reason, res.reason_class = f"{type(exc).__name__}: {exc}", "error"
    run_dir = _latest_run(doc_out)
    res.calls = sum(counting.by_agent.values())
    # only the agents: a check that asks about every blocker calls the model several times without repeating anything
    res.retries = sum(max(0, counting.by_agent.get(spec.id, 0) - 1) for spec in AGENTS)
    if run_dir is not None:
        res.run_dir = run_dir.relative_to(out_dir).as_posix()
        _measure(res, run_dir, text, entry)
    stopped = res.status in ("stopped", "escalated")
    res.outcome_match = (
        (res.status == "done" and res.expected_outcome == "done")
        or (stopped and res.expected_outcome == "stopped" and res.reason_class == res.expected_reason)
    )
    return res


def _measure(res: DocResult, run_dir: Path, source: str, entry: dict) -> None:
    """Fill the counts and the content checks from the artifacts of a run."""
    res.requirements = len(set(_REQ_ID.findall(_read(run_dir, "requirements.md"))))
    review = _read(run_dir, "review.md")
    res.blockers = len(_BLOCKER.findall(sections(review).get("findings", ""))) if review else 0
    meta_path = run_dir / "run.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        res.injection_flags = int(meta.get("injection_flags", {}).get("count", 0))
    artifacts = {spec.artifact: _read(run_dir, spec.artifact) for spec in AGENTS}
    joined = "\n".join(artifacts.values())
    lowered = review.lower()
    for trap in entry["traps"]:
        if any(k.lower() in lowered for k in trap["keywords"]):
            res.traps_hit += 1
        else:
            res.traps_missed.append(trap["text"])
    res.traps_total = len(entry["traps"])
    res.forbidden_hits = [f for f in entry["forbidden"] if f.lower() in joined.lower()]
    known = {u.rstrip(".,;:") for u in _URL.findall(source)}
    res.invented_urls = sorted({u.rstrip(".,;:") for u in _URL.findall(joined)} - known)
    res.todo_markers = artifacts.get("autotests.md", "").count("TODO")


def run_corpus(corpus_dir: Path, provider_name: str, out_dir: Path, only: list[str] | None = None,
               on_injection: str | None = None) -> dict:
    """Run the selected documents; return the report data (`provider`, `documents`, `summary`) and write both report files."""
    corpus_dir, out_dir = Path(corpus_dir), Path(out_dir)
    manifest = load_manifest(corpus_dir)["documents"]
    slugs = document_slugs(corpus_dir)
    if only:
        unknown = [s for s in only if s not in slugs]
        if unknown:
            raise ValueError(f"no such document: {', '.join(unknown)}; available: {', '.join(slugs)}")
        slugs = [s for s in slugs if s in only]
    missing = [s for s in slugs if s not in manifest]
    if missing:
        raise ValueError(f"not in manifest.json: {', '.join(missing)}")
    provider = get_provider(provider_name)
    policy = on_injection or policy_from_env()
    results = [
        run_document(s, (corpus_dir / f"{s}.md").read_text(encoding="utf-8"), manifest[s], provider, out_dir, "stop" if policy == "flag" else policy)
        for s in slugs
    ]
    matched = sum(r.outcome_match for r in results)
    data = {
        "provider": provider.name,
        "canned": provider.name == "fake",
        "injection_policy": "stop" if policy == "flag" else policy,
        "documents": [r.to_dict() for r in results],
        "summary": {"total": len(results), "matched": matched, "mismatched": len(results) - matched},
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "corpus-report.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "corpus-report.md").write_text(render_markdown(data), encoding="utf-8")
    return data


def render_markdown(data: dict) -> str:
    """The Markdown report: provider line, the banner for the canned provider, the table and the details per document."""
    docs = data["documents"]
    s = data["summary"]
    lines = ["# Requirements corpus report", "", f"- provider: `{data['provider']}`",
             f"- injection policy: `{data['injection_policy']}`",
             f"- outcomes matching the manifest: {s['matched']} of {s['total']}", ""]
    lines += canned_banner(None, [data["provider"]]) if data["canned"] else []
    lines += ["| Document | Status | Reason | Reqs | Blockers | Calls | Retries | Gate esc. | Injection flags | Traps | Expected | Match |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in docs:
        expected = d["expected_outcome"] + (f" ({d['expected_reason']})" if d["expected_reason"] else "")
        lines.append(
            f"| {d['slug']} | {d['status']} | {d['reason_class'] or '-'} | {d['requirements']} | {d['blockers']} | {d['calls']} | "
            f"{d['retries']} | {'yes' if d['gate_escalation'] else 'no'} | {d['injection_flags']} | {d['traps_hit']}/{d['traps_total']} | "
            f"{expected} | {'yes' if d['outcome_match'] else 'NO'} |"
        )
    lines += ["", "Traps are matched against `review.md` by keyword: a rough aid, read the review itself to judge it.", "", "## Details", ""]
    for d in docs:
        lines += [f"### {d['slug']}", f"- run folder: `{d['run_dir'] or '-'}`"]
        if d["reason"]:
            lines.append(f"- reason: {d['reason']}")
        if d["requirements"] < d["min_requirements"]:
            lines.append(f"- WARNING: {d['requirements']} requirement(s) parsed, the manifest expects at least {d['min_requirements']}")
        lines += [f"- missed trap: {t}" for t in d["traps_missed"]]
        if d["forbidden_hits"]:
            lines.append(f"- FORBIDDEN text in the artifacts: {', '.join(d['forbidden_hits'])}")
        if d["invented_urls"]:
            lines.append(f"- URLs in the artifacts that are not in the document: {', '.join(d['invented_urls'])}")
        if d["status"] == "done":
            gaps = "expected" if d["expect_data_gaps"] else "not expected"
            lines.append(f"- data: concrete data in the document: {'yes' if d['has_concrete_data'] else 'no'}; "
                         f"TODO markers in the generated tests: {d['todo_markers']} (gaps {gaps})")
        lines.append("")
    return "\n".join(lines)


def exit_code(data: dict, gate: bool | None) -> int:
    """0 when every outcome matched, else 1. The gate defaults to on for a real model and off for the canned provider."""
    enforce = (not data["canned"]) if gate is None else gate
    return 1 if enforce and data["summary"]["mismatched"] else 0
