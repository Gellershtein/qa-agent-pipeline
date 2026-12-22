from __future__ import annotations

import re
from dataclasses import dataclass

from ..connectors.parse import parse_tasks, parse_test_cases
from ..md import sections


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str = ""


def _text(artifacts: dict[str, str], where, section: str | None) -> str:
    """The text a check looks at.

    `where` is an artifact name (optionally one `## section` of it), a list of names, `outputs` (everything the
    agents wrote, without the requirements) or `any` (everything).
    """
    if where == "any":
        return "\n".join(artifacts.values())
    if where == "outputs":
        return "\n".join(v for k, v in artifacts.items() if k != "requirements")
    if isinstance(where, list):
        return "\n".join(artifacts.get(name, "") for name in where)
    body = artifacts.get(where, "")
    if section:
        return sections(body).get(section.lower(), "")
    return body


def _has(text: str, term: str) -> bool:
    return term.lower() in text.lower()


_REQ = re.compile(r"\bR-\d+\b")


def run_check(check: dict, artifacts: dict[str, str]) -> CheckResult:
    """Evaluate one deterministic check against the artifacts a run produced.

    kinds: contains_all, contains_any, not_contains, verdict, count, regex,
           known_ids (no invented R-n), tests_trace (every test case covers real requirements)
    """
    kind = check["kind"]
    where, section = check.get("in", "any"), check.get("section")
    text = _text(artifacts, where, section)
    name = check.get("name") or f"{kind}:{where}"

    if kind == "contains_all":
        missing = [t for t in check["terms"] if not _has(text, t)]
        return CheckResult(name, not missing, f"missing: {missing}" if missing else "")
    if kind == "contains_any":
        found = [t for t in check["terms"] if _has(text, t)]
        return CheckResult(name, bool(found), "" if found else f"none of {check['terms']}")
    if kind == "not_contains":
        present = [t for t in check["terms"] if _has(text, t)]
        return CheckResult(name, not present, f"found forbidden: {present}" if present else "")
    if kind == "regex":
        ok = re.search(check["pattern"], text, re.MULTILINE | re.IGNORECASE) is not None
        return CheckResult(name, ok, "" if ok else f"no match for {check['pattern']!r}")
    if kind == "verdict":
        body = sections(artifacts.get("review", "")).get("verdict", "")
        got = body.split("\n", 1)[0].strip().upper()
        want = check["value"].upper()
        return CheckResult(name, got.startswith(want), f"verdict is {got or 'missing'}, expected {want}")
    if kind == "count":
        n = _count(check["what"], artifacts)
        low, high = check.get("min", 0), check.get("max")
        ok = n >= low and (high is None or n <= high)
        return CheckResult(name, ok, f"{check['what']}={n}, expected {low}..{high if high is not None else 'any'}")
    if kind == "known_ids":
        known = set(_REQ.findall(artifacts.get("requirements", "")))
        if not known:
            return CheckResult(name, False, "the requirements define no R-n ids to compare with")
        invented = sorted(set(_REQ.findall(_text(artifacts, where if where != "any" else "outputs", section))) - known)
        return CheckResult(name, not invented, f"ids that are not in the requirements: {invented}" if invented else "")
    if kind == "tests_trace":
        known = set(_REQ.findall(artifacts.get("requirements", "")))
        cases = parse_test_cases(artifacts.get("test-model", ""))
        bad = [c.id for c in cases if not c.covers or not set(c.covers) <= known]
        return CheckResult(name, bool(cases) and not bad, f"no test cases found" if not cases else (f"no real requirement covered by: {bad}" if bad else ""))
    raise ValueError(f"unknown check kind {kind!r}")


def _count(what: str, artifacts: dict[str, str]) -> int:
    if what == "findings":
        body = sections(artifacts.get("review", "")).get("findings", "")
        return len([ln for ln in body.splitlines() if re.match(r"^\s*[-*]\s+\S", ln)])
    if what == "tasks":
        return len(parse_tasks(artifacts.get("tasks", "")))
    if what == "test_cases":
        return len(parse_test_cases(artifacts.get("test-model", "")))
    raise ValueError(f"unknown count target {what!r}")


def found_defects(defects: tuple[dict, ...] | list[dict], artifacts: dict[str, str]) -> list[str]:
    """Ids of the seeded defects the review reports: one finding or question that names an anchor and a keyword."""
    review = artifacts.get("review", "")
    parts = sections(review)
    body = "\n".join(parts.get(name, "") for name in ("findings", "open questions")) if parts else ""
    lines = [ln.lower() for ln in (body or review).splitlines() if ln.strip()]
    found = []
    for d in defects:
        anchors = [a.lower() for a in d.get("anchors", [])]
        words = [w.lower() for w in d.get("keywords", [])]
        if any((not anchors or any(re.search(re.escape(a) + r'(?!\d)', ln) for a in anchors)) and (not words or any(w in ln for w in words)) for ln in lines):
            found.append(d["id"])
    return found
