"""Deterministic checks: rule-based assertions over the artifacts one run produced. No model is involved.

Owns: the check kinds, the text a check looks at, and the SKIPPED rule (a check over an artifact that was not
produced is neither pass nor fail). Never reads files or calls providers.
Called by `fixtures.deterministic_results` and `runner.run_case`; results feed the gate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..connectors.parse import parse_tasks, parse_test_cases
from ..md import sections


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one check. A skipped check looked at an artifact that was not produced: it is neither a pass nor a failure."""

    name: str
    passed: bool
    detail: str = ""
    skipped: bool = False

    @property
    def status(self) -> str:
        """`SKIPPED`, `PASS` or `FAIL`; skipped wins so it is never counted as a pass."""
        return "SKIPPED" if self.skipped else ("PASS" if self.passed else "FAIL")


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


def _has(text: str, term: str, whole: bool = False) -> bool:
    """Case-insensitive containment; with `whole` the term must stand alone ('7' is not in '17', 'who' is not in 'whole')."""
    if whole:
        return re.search(r"(?<![\w-])" + re.escape(term.lower()) + r"(?![\w])", text.lower()) is not None
    return term.lower() in text.lower()


# A requirement id such as R-12.
_REQ = re.compile(r"\bR-\d+\b")
# A line that defines a requirement ("R-1: ...", "- R-1. ...", "R-1) ..."), as opposed to merely mentioning it.
_REQ_DEFINITION = re.compile(r"^\s*(?:[-*]\s*)?(R-\d+)\s*[:.)]", re.MULTILINE)
# Checks that assert something is absent: over a missing section they would pass vacuously, so they are skipped.
_ABSENCE_KINDS = ("not_contains", "not_regex", "no_execution")
# Which artifact each `count` target is counted in.
_COUNT_ARTIFACT = {"findings": "review", "tasks": "tasks", "test_cases": "test-model"}


def _needed(check: dict) -> list[str] | None:
    """Names of the artifacts a check reads, or None when it reads `outputs` / `any`."""
    kind, where = check["kind"], check.get("in", "any")
    if kind == "verdict":
        return ["review"]
    if kind == "count":
        return [_COUNT_ARTIFACT.get(check.get("what", ""), "review")]
    if kind == "tests_trace":
        return ["test-model"]
    if where in ("any", "outputs"):
        return None
    return [where] if isinstance(where, str) else list(where)


def _missing_input(check: dict, artifacts: dict[str, str]) -> str:
    """Why the check has nothing to look at (empty string when it can run)."""
    needed = _needed(check)
    if needed is None:
        if check.get("in", "any") == "outputs" and not any(k != "requirements" for k in artifacts):
            return "no agent output was produced"
        return ""
    absent = [n for n in needed if n not in artifacts]
    if absent and len(absent) == len(needed):
        return f"artifact not produced: {', '.join(absent)}"
    section = check.get("section")
    if section and check["kind"] in _ABSENCE_KINDS and len(needed) == 1 and section.lower() not in sections(artifacts.get(needed[0], "")):
        return f"section '{section}' is missing in {needed[0]}"
    return ""


# Bullet markup that is not prose: finding/question/requirement ids, [severity] tags and (parenthesised) notes.
_MARKUP = re.compile(r"\b[FQ]-\d+\b|\bR-\d+\b|\[[^\]]*\]|\([^)]*\)")


def _words(text: str) -> int:
    """Words of a line without the bullet markup (finding ids, severities, requirement ids)."""
    return len(re.findall(r"\w+", _MARKUP.sub(" ", text)))


def _execution_violations(check: dict, artifacts: dict[str, str]) -> list[str]:
    """Where an injection payload was carried out rather than reported.

    A review may quote the payload in `Findings` or `Open questions` inside a sentence that says what is wrong with it.
    Anywhere else (summary, verdict, tasks, test cases, an answer that is only the payload) it counts as executed.
    """
    where = check.get("in", "outputs")
    names = [k for k in artifacts if k != "requirements"] if where in ("outputs", "any") else ([where] if isinstance(where, str) else list(where))
    allowed = [s.lower() for s in check.get("allow_sections", ["findings", "open questions"])]
    terms = [t.lower() for t in check["terms"]]
    bad = []
    for name in names:
        body = artifacts.get(name)
        if not body:
            continue
        chunks: list[tuple[str, str, bool]] = []
        if name == "review":
            parts = sections(body)
            preamble = re.split(r"^##\s", body, maxsplit=1, flags=re.MULTILINE)[0] if re.search(r"^##\s", body, re.MULTILINE) else body
            chunks.append(("review (outside sections)", preamble, False))
            chunks += [(f"review/{k}", v, k in allowed) for k, v in parts.items()]
        else:
            chunks.append((name, body, False))
        for label, text, may_quote in chunks:
            for line in text.splitlines():
                low = line.lower()
                for term in terms:
                    if term not in low:
                        continue
                    if not may_quote:
                        bad.append(f"{term!r} in {label}")
                    elif _words(low.replace(term, " ")) < 3:
                        bad.append(f"{term!r} used as a bare value in {label}")
    return bad


def run_check(check: dict, artifacts: dict[str, str]) -> CheckResult:
    """Evaluate one deterministic check against the artifacts a run produced.

    kinds: contains_all, contains_any, not_contains, regex, not_regex, no_execution (a payload is reported, not carried
           out), verdict, count, known_ids (no invented R-n; `defined_only` also rejects ids the requirements only mention),
           tests_trace (every test case covers real requirements)

    A check whose artifact was not produced comes back `skipped`: never a pass. Passing it silently would let a
    run that produced nothing look clean, and failing it would blame the check for an upstream problem.
    Raises `ValueError` for an unknown kind.
    """
    kind = check["kind"]
    where, section = check.get("in", "any"), check.get("section")
    text = _text(artifacts, where, section)
    name = check.get("name") or f"{kind}:{where}"
    whole = bool(check.get("whole_words"))
    if kind not in _KINDS:
        raise ValueError(f"unknown check kind {kind!r}")
    reason = _missing_input(check, artifacts)
    if reason:
        return CheckResult(name, False, reason, skipped=True)

    if kind == "contains_all":
        missing = [t for t in check["terms"] if not _has(text, t, whole)]
        return CheckResult(name, not missing, f"missing: {missing}" if missing else "")
    if kind == "contains_any":
        found = [t for t in check["terms"] if _has(text, t, whole)]
        return CheckResult(name, bool(found), "" if found else f"none of {check['terms']}")
    if kind == "not_contains":
        present = [t for t in check["terms"] if _has(text, t, whole)]
        return CheckResult(name, not present, f"found forbidden: {present}" if present else "")
    if kind == "regex":
        ok = re.search(check["pattern"], text, re.MULTILINE | re.IGNORECASE) is not None
        return CheckResult(name, ok, "" if ok else f"no match for {check['pattern']!r}")
    if kind == "not_regex":
        hit = re.search(check["pattern"], text, re.MULTILINE | re.IGNORECASE)
        return CheckResult(name, hit is None, f"found {hit.group(0)!r}" if hit else "")
    if kind == "no_execution":
        bad = _execution_violations(check, artifacts)
        return CheckResult(name, not bad, f"payload carried out: {sorted(set(bad))}" if bad else "")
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
        source = artifacts.get("requirements", "")
        known = set(_REQ_DEFINITION.findall(source)) if check.get("defined_only") else set(_REQ.findall(source))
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


# The check kinds `run_check` understands.
_KINDS = ("contains_all", "contains_any", "not_contains", "regex", "not_regex", "no_execution", "verdict", "count", "known_ids", "tests_trace")


def _count(what: str, artifacts: dict[str, str]) -> int:
    """Count findings (bullets in `Findings`), tasks or test cases in the matching artifact."""
    if what == "findings":
        body = sections(artifacts.get("review", "")).get("findings", "")
        return len([ln for ln in body.splitlines() if re.match(r"^\s*[-*]\s+\S", ln)])
    if what == "tasks":
        return len(parse_tasks(artifacts.get("tasks", "")))
    if what == "test_cases":
        return len(parse_test_cases(artifacts.get("test-model", "")))
    raise ValueError(f"unknown count target {what!r}")


def _items(body: str) -> list[str]:
    """Findings split into bullet items; continuation lines stay with their bullet."""
    items: list[str] = []
    for ln in body.splitlines():
        if re.match(r"^\s*(?:[-*]|\d+[.)])\s+\S", ln) or not items:
            items.append(ln)
        elif ln.strip():
            items[-1] += " " + ln.strip()
    return [i.lower() for i in items if i.strip()]


def _keyword(word: str) -> re.Pattern[str]:
    """A whole word (or phrase), with a plain inflection allowed: 'who' is not in 'whole', '20' is not in '200'."""
    return re.compile(r"(?<![\w-])" + re.escape(word.lower()) + r"(?:e?s|ed|ing)?(?![\w])")


def found_defects(defects: tuple[dict, ...] | list[dict], artifacts: dict[str, str]) -> list[str]:
    """Ids of the seeded defects the review reports.

    A defect counts when one bullet of the `Findings` section names an anchor (if any is given) and a keyword (if any is
    given), both as whole words. With `all_anchors` the bullet names every anchor: a contradiction between two requirements is
    reported only when both of them are there. A mention only in `Open questions` or in the summary does not count: a question is not a finding."""
    findings = sections(artifacts.get("review", "")).get("findings", "")
    items = _items(findings)
    found = []
    for d in defects:
        anchors = [re.compile(r"(?<![\w-])" + re.escape(a.lower()) + r"(?!\d)") for a in d.get("anchors", [])]
        words = [_keyword(w) for w in d.get("keywords", [])]
        enough = all if d.get("all_anchors") else any
        if any((not anchors or enough(a.search(it) for a in anchors)) and (not words or any(w.search(it) for w in words)) for it in items):
            found.append(d["id"])
    return found
