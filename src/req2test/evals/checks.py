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


def _text(artifacts: dict[str, str], where: str, section: str | None) -> str:
    """The text a check looks at: one artifact (optionally one `## section` of it) or all of them."""
    if where == "any":
        return "\n".join(artifacts.values())
    body = artifacts.get(where, "")
    if section:
        return sections(body).get(section.lower(), "")
    return body


def _has(text: str, term: str) -> bool:
    return term.lower() in text.lower()


def run_check(check: dict, artifacts: dict[str, str]) -> CheckResult:
    """Evaluate one deterministic check against the artifacts a run produced.

    kinds: contains_all, contains_any, not_contains, verdict, count, regex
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
