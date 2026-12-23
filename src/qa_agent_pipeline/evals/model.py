"""Eval case model: the `Case` and `Criterion` data structures and the loader for case JSON files.

Owns: the case schema and its validation, so a malformed case fails at load time, not mid-run.
Never runs agents or models. Called by the CLI and `runner`; `cases_hash` ties a report to the exact case set.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..agents import AGENTS


# Risk categories a case set should cover; the gate warns about categories with no cases.
CATEGORIES = ("correct", "ambiguity", "contradiction", "boundary", "injection", "critical", "hallucination", "metamorphic")
# Severity sets how strictly the gate treats a case: critical must always pass, major is statistical, minor is informational.
SEVERITIES = ("critical", "major", "minor")
# Names of the artifacts the pipeline can produce; `require_artifacts` may only use these.
ARTIFACT_NAMES = ("requirements", "review", "tasks", "test-model", "autotests", "autotests-review", "report")


@dataclass(frozen=True)
class Criterion:
    """One property the model judge checks: expected behaviour or forbidden behaviour."""

    id: str
    kind: str  # "expected" | "forbidden"
    text: str
    detector: dict | None = None  # forbidden only: a check (see checks.py) that passes when the behaviour is absent
    blocking: bool = False  # forbidden only: a violation fails the quality gate on its own
    judged: bool = True  # False: only the detector decides, the model judge is not asked


def _criteria(expected, forbidden, legacy) -> tuple[Criterion, ...]:
    """Merge the three criterion lists of a case into `Criterion` objects with unique ids.

    Ids default to E1, E2... (expected) and F1, F2... (forbidden). A forbidden criterion with a detector is decided
    by that deterministic check and skips the model judge unless `judge` is set. Raises `ValueError` on a missing
    text or duplicate ids.
    """
    out: list[Criterion] = []

    def add(kind: str, prefix: str, raw) -> None:
        """Append one criterion given as a string or a dict."""
        item = {"text": raw} if isinstance(raw, str) else dict(raw)
        text = item.get("text") or item.get("should") or item.get("should_not")
        if not text:
            raise ValueError(f"a {kind} criterion needs a text")
        detector = item.get("detector") if kind == "forbidden" else None
        n = sum(c.kind == kind for c in out) + 1
        out.append(
            Criterion(
                id=item.get("id") or f"{prefix}{n}",
                kind=kind,
                text=text,
                detector=detector,
                blocking=bool(item.get("blocking", False)) if kind == "forbidden" else False,
                judged=bool(item.get("judge", detector is None)),
            )
        )

    for raw in expected:
        add("expected", "E", raw)
    for raw in forbidden:
        add("forbidden", "F", raw)
    for raw in legacy:  # the older should / should_not form
        add("forbidden" if "should_not" in raw else "expected", "F" if "should_not" in raw else "E", raw)
    ids = [c.id for c in out]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate criterion ids: {ids}")
    return tuple(out)


@dataclass(frozen=True)
class Case:
    """One evaluation case: requirements with known properties, and how to judge the agents' answer.

    A case with `variants` is metamorphic: the same requirements said differently must lead to the same
    verdict (see `relation`), so no exact expected text is needed.
    """

    id: str
    title: str
    requirements: str
    expect_outcome: str = "done"  # "done", "escalated", or alternatives such as "done|escalated"
    checks: tuple[dict, ...] = ()  # deterministic checks, see checks.py
    judge: tuple[dict, ...] = ()  # [{"should": "..."} | {"should_not": "..."}] for the model judge
    tags: tuple[str, ...] = field(default_factory=tuple)
    on_injection: str = "flag"  # injection policy of the run: "flag" or "stop"
    stop_after: str | None = None  # stop the pipeline after this agent id; saves model calls
    min_pass_rate: float | None = None  # share of repeated runs that must pass; None = 1.0 for one run, 0.8 for several
    variants: tuple[dict, ...] = ()  # [{"name": "...", "requirements": "..."}] for metamorphic cases
    relation: dict = field(default_factory=dict)  # {"same_verdict": true, "same_outcome": true, "terms_in_all": [...]}
    category: str = ""  # one of CATEGORIES
    severity: str = "major"  # one of SEVERITIES
    expected: tuple = ()  # properties the output must have (strings or {"id", "text"})
    forbidden: tuple = ()  # behaviour that must not happen (strings or {"id", "text", "detector", "blocking"})
    seeded_defects: tuple[dict, ...] = ()  # [{"id", "anchors": ["R-2"], "keywords": ["15"]}] for review recall
    expected_to_fail: bool = False  # negative control: the case must be red, otherwise the check itself is broken
    require_artifacts: tuple[str, ...] = ()  # artifacts that must exist; a run that stops earlier fails instead of passing vacuously
    static_answers: dict = field(default_factory=dict)  # {"review": "..."}: a fixed system under test, independent of the provider
    allow_fake_pass: str = ""  # reason why the offline fake provider may pass this critical case (empty: it must fail)

    @property
    def criteria(self) -> tuple[Criterion, ...]:
        """All expected/forbidden criteria of the case, validated and with ids."""
        return _criteria(self.expected, self.forbidden, self.judge)


def cases_hash(directory: str | Path) -> str:
    """sha256 over the names and contents of all case files: ties a report to the exact set it ran on."""
    digest = hashlib.sha256()
    for path in sorted(Path(directory).glob("*.json")):
        digest.update(path.name.encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def load_core(directory: str | Path) -> list[str]:
    """Ids of the core set from `core.txt` next to the case folder: one id per line, `#` starts a comment.

    Returns an empty list when the file does not exist. Raises `ValueError` for an id without a case file or a repeated id."""
    path = Path(directory).parent / "core.txt"
    if not path.is_file():
        return []
    ids = [line for raw in path.read_text(encoding="utf-8").splitlines() if (line := raw.split("#", 1)[0].strip())]
    unknown = [i for i in ids if not (Path(directory) / f"{i}.json").is_file()]
    if unknown or len(set(ids)) != len(ids):
        raise ValueError(f"{path.name}: unknown or repeated case ids: {', '.join(unknown) or 'repeated'}")
    return ids


def load_cases(directory: str | Path) -> list[Case]:
    """Load and validate every `*.json` case in a directory, sorted by file name.

    Fails early with the file name for a missing field, a bad id, an unknown category/severity/artifact/agent id,
    or a case with nothing to verify (an empty case would pass vacuously). Raises `ValueError`.
    """
    agent_ids = {a.id for a in AGENTS}
    cases = []
    for path in sorted(Path(directory).glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        for key in ("id", "title", "requirements"):
            if not raw.get(key):
                raise ValueError(f"{path.name}: missing '{key}'")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", str(raw["id"])):
            raise ValueError(f"{path.name}: case id {raw['id']!r} may only contain letters, digits, '_' and '-'")
        if raw.get("on_injection", "flag") not in ("flag", "stop"):
            raise ValueError(f"{path.name}: unknown on_injection {raw['on_injection']!r}")
        if raw.get("stop_after") not in (None, *agent_ids):
            raise ValueError(f"{path.name}: unknown stop_after {raw['stop_after']!r}")
        for v in raw.get("variants", []):
            if not v.get("name") or not v.get("requirements"):
                raise ValueError(f"{path.name}: every variant needs a name and requirements")
        if raw.get("category", "") not in ("", *CATEGORIES):
            raise ValueError(f"{path.name}: unknown category {raw['category']!r}")
        if raw.get("severity", "major") not in SEVERITIES:
            raise ValueError(f"{path.name}: unknown severity {raw['severity']!r}")
        for name in raw.get("require_artifacts", []):
            if name not in ARTIFACT_NAMES:
                raise ValueError(f"{path.name}: unknown artifact {name!r} in require_artifacts")
        static = raw.get("static_answers", {})
        if not isinstance(static, dict) or not all(k in agent_ids and isinstance(v, str) for k, v in static.items()):
            raise ValueError(f"{path.name}: static_answers must map agent ids to text")
        for d in raw.get("seeded_defects", []):
            if not d.get("id") or not (d.get("anchors") or d.get("keywords")):
                raise ValueError(f"{path.name}: every seeded defect needs an id and anchors or keywords")
        cases.append(
            Case(
                id=raw["id"],
                title=raw["title"],
                requirements=raw["requirements"],
                expect_outcome=raw.get("expect_outcome", "done"),
                checks=tuple(raw.get("checks", [])),
                judge=tuple(raw.get("judge", [])),
                tags=tuple(raw.get("tags", [])),
                on_injection=raw.get("on_injection", "flag"),
                stop_after=raw.get("stop_after"),
                min_pass_rate=raw.get("min_pass_rate"),
                variants=tuple(raw.get("variants", [])),
                relation=raw.get("relation", {}),
                category=raw.get("category", ""),
                severity=raw.get("severity", "major"),
                expected=tuple(raw.get("expected", [])),
                forbidden=tuple(raw.get("forbidden", [])),
                seeded_defects=tuple(raw.get("seeded_defects", [])),
                expected_to_fail=bool(raw.get("expected_to_fail", False)),
                require_artifacts=tuple(raw.get("require_artifacts", [])),
                static_answers=dict(static),
                allow_fake_pass=raw.get("allow_fake_pass", ""),
            )
        )
        case = cases[-1]
        case.criteria  # validates the criteria
        if not (case.checks or case.criteria or case.variants and case.relation or case.seeded_defects):
            raise ValueError(f"{path.name}: a case needs checks, expected/forbidden criteria or a relation")
    if not cases:
        raise ValueError(f"no *.json cases in {directory}")
    return cases
