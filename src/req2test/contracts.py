"""Machine-checked output contracts of the agents.

Every validator takes the agent's whole answer and returns a list of problems (empty = the answer follows the
contract). The gate runs them, so a malformed answer is retried once and then handed to a person instead of
reaching the connectors or the next agent.

Ids: `R-n` a requirement, `F-n` a review finding, `Q-n` an open question, `TC-n` a test case.
"""

from __future__ import annotations

import re

from .md import sections

SEVERITY = r"(?:blocker|major|minor)"
_FINDING = re.compile(rf"^\s*[-*]\s*F-\d+\s*\[{SEVERITY}\]\s*\(R-\d+(?:\s*,\s*R-\d+)*\)\s*\S")
_QUESTION = re.compile(r"^\s*[-*]\s*Q-\d+\s*:\s*\S")
_TASK = re.compile(r"^\s*\d+\.\s+\S.*\b[FQ]-\d+\b")
_COVERAGE = re.compile(r"^\s*[-*]?\s*(R-\d+)\s*:\s*(UNCOVERED|TC-\d+(?:\s*,\s*TC-\d+)*)\s*\.?\s*$")
_ISSUE = re.compile(r"^\s*[-*]\s*\[(?:high|medium|low)\]\s*TC-\d+\s*:\s*\S")
_TRACE = re.compile(r"^\s*[-*]?\s*(TC-\d+)\s*:\s*(covered|partial|missing)\s+-\s+\S")
_RISK = re.compile(r"^\s*[-*]\s*\[(?:high|medium|low)\]\s*\S")
_STEP = re.compile(r"^\s*\d+\.\s+\S")


def _lines(body: str) -> list[str]:
    return [line for line in body.splitlines() if line.strip()]


def _is_none(body: str) -> bool:
    return body.strip().lower().rstrip(".") == "none"


def validate_review(output: str) -> list[str]:
    sec = sections(output)
    issues: list[str] = []
    findings = sec.get("findings", "")
    if findings and not _is_none(findings):
        bullets = [ln for ln in _lines(findings) if re.match(r"^\s*[-*]\s", ln)]
        if not bullets:
            issues.append("Findings: write one bullet per finding, or `None`")
        ids: list[str] = []
        for ln in bullets:
            if not _FINDING.match(ln):
                issues.append(f'Findings: not in the shape `- F-1 [blocker|major|minor] (R-2) "quote": problem`: {ln.strip()[:60]}')
            else:
                ids.append(re.search(r"F-\d+", ln).group(0))
        if len(ids) != len(set(ids)):
            issues.append("Findings: finding ids must be unique")
    questions = sec.get("open questions", "")
    if questions and not _is_none(questions):
        for ln in _lines(questions):
            if re.match(r"^\s*[-*]\s", ln) and not _QUESTION.match(ln):
                issues.append(f"Open questions: not in the shape `- Q-1: question`: {ln.strip()[:60]}")
    verdict = sec.get("verdict", "").split("\n", 1)[0].strip()
    if verdict and verdict not in ("READY", "NEEDS_CLARIFICATION"):
        issues.append("Verdict: the first line must be exactly READY or NEEDS_CLARIFICATION")
    elif verdict == "READY" and re.search(r"\[blocker\]", findings, re.IGNORECASE):
        issues.append("Verdict: READY contradicts an open [blocker] finding")
    return issues


def validate_tasks(output: str) -> list[str]:
    body = sections(output).get("tasks", "")
    if not body or _is_none(body):
        return []
    issues = []
    for ln in _lines(body):
        if not _STEP.match(ln):
            issues.append(f"Tasks: keep every task on one numbered line: {ln.strip()[:60]}")
        elif not _TASK.match(ln):
            issues.append(f"Tasks: every task must name the finding (F-n) or question (Q-n) it resolves: {ln.strip()[:60]}")
    return issues


def validate_test_model(output: str) -> list[str]:
    from .connectors.parse import parse_test_cases

    sec = sections(output)
    cases = parse_test_cases(output)
    issues: list[str] = []
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        issues.append("Test cases: test case ids must be unique")
    for c in cases:
        for name, ok in (("Steps", bool(c.steps)), ("Expected", bool(c.expected)), ("Covers", bool(c.covers))):
            if not ok:
                issues.append(f"{c.id}: missing or empty '{name}' (Covers needs R-n ids)")
    coverage: dict[str, set[str]] = {}
    for ln in _lines(sec.get("coverage", "")):
        m = _COVERAGE.match(ln)
        if not m:
            issues.append(f"Coverage: use `R-1: TC-1, TC-2` or `R-1: UNCOVERED` per line: {ln.strip()[:60]}")
        else:
            coverage[m.group(1)] = set() if m.group(2) == "UNCOVERED" else set(re.findall(r"TC-\d+", m.group(2)))
    if sec.get("coverage") and not coverage and not issues:
        issues.append("Coverage: no line in the shape `R-1: TC-1`")
    for c in cases:
        for r in c.covers:
            if r in coverage and c.id not in coverage[r]:
                issues.append(f"Coverage: {c.id} covers {r} but the Coverage section does not list it")
            elif r not in coverage and coverage:
                issues.append(f"Coverage: {r} (covered by {c.id}) has no line in the Coverage section")
    return issues


def validate_autotests_review(output: str) -> list[str]:
    sec = sections(output)
    issues = []
    body = sec.get("issues", "")
    if body and not _is_none(body):
        for ln in _lines(body):
            if not _ISSUE.match(ln):
                issues.append(f"Issues: use `- [high|medium|low] TC-1: problem -> change`: {ln.strip()[:60]}")
    trace = sec.get("traceability", "")
    if trace:
        lines = _lines(trace)
        for ln in lines:
            if not _TRACE.match(ln):
                issues.append(f"Traceability: use `TC-1: covered|partial|missing - reason`: {ln.strip()[:60]}")
        if not lines:
            issues.append("Traceability: one line per test case")
    return issues


def validate_report(output: str) -> list[str]:
    sec = sections(output)
    issues = []
    risks = sec.get("risks", "")
    if risks and not _is_none(risks):
        for ln in _lines(risks):
            if not _RISK.match(ln):
                issues.append(f"Risks: use `- [high|medium|low] risk (R-n or TC-n if it has a source)`: {ln.strip()[:60]}")
    steps = sec.get("next steps", "")
    for ln in _lines(steps):
        if not _STEP.match(ln):
            issues.append(f"Next steps: use a numbered list: {ln.strip()[:60]}")
    return issues
