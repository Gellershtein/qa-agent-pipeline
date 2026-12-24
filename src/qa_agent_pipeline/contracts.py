"""Machine-checked output contracts of the agents.

Role in the flow: one pure validator per agent (review ... report), wired in through `agents.AGENTS`. It only reads
text and never calls a model or changes anything. Called by `gates.check_gate`.

Every validator takes the agent's whole answer and returns a list of problems (empty = the answer follows the
contract). The gate runs them, so a malformed answer is retried once and then handed to a person instead of
reaching the connectors or the next agent.

Ids: `R-n` a requirement, `F-n` a review finding, `Q-n` an open question, `TC-n` a test case.
"""

from __future__ import annotations

import re

from .md import sections, verdict_word

# severity words accepted in a review finding
SEVERITY = r"(?:blocker|major|minor)"
# `- F-1 [major] (R-2, R-3) "quote": problem`; a remark about many requirements may name a range: `(R-1 to R-7)` or `(R-1..R-7)`;
# a finding about text without an id says so, `(no id)`, or names the part of the document, `(Out of scope)`; a vague `(everything)` is refused
_PLACE = r"(?:R-\d+(?:\s*(?:\bto\b|\.\.\.?|\u2026|\u2013|-)\s*R-\d+)?|(?!r[\s-]*\d)(?!(?:everything|all|general|various|many|several|others?|more|rest|none|n/a)\b)[^\W\d_][^(),\n]{1,60})"
_FINDING = re.compile(
    rf"^\s*[-*]\s*F-\d+\s*\[{SEVERITY}\]\s*"
    rf"\({_PLACE}(?:\s*(?:,|;|\band\b)\s*{_PLACE})*\)\s*\S",
    re.IGNORECASE,
)
# an indented list item under a finding: a detail of that finding. An item with its own F-n id or severity is a finding, not a detail
_DETAIL = re.compile(rf"^\s{{2,}}[-*]\s+(?!.*\[{SEVERITY}\])(?!F-\d)\S", re.IGNORECASE)
# `- Q-1: question`
_QUESTION = re.compile(r"^\s*[-*]\s*Q-\d+\s*:\s*\S")
# numbered task line that names the finding or question it resolves (F-n / Q-n)
_TASK = re.compile(r"^\s*\d+\.\s+\S.*\b[FQ]-\d+\b")
# a heading that is meant to be a test case, and the only shape the connectors can read
_CASE_HEADING = re.compile(r"^###\s+[*_`\[(]*TC[\s-]*\d.*$", re.MULTILINE | re.IGNORECASE)
_CASE_TITLE = re.compile(r"^###\s+TC-\d+:[ \t]*\S")
# `R-1: TC-1, TC-2` or `R-1: UNCOVERED`
_COVERAGE = re.compile(r"^\s*[-*]?\s*(R-\d+)\s*:\s*(UNCOVERED|TC-\d+(?:\s*,\s*TC-\d+)*)\s*\.?\s*$")
# `Note: ...` under the coverage map: a remark for the reader, not a coverage line
_COVERAGE_NOTE = re.compile(r"(?i)^\s*[-*>]?\s*[*_]{0,2}notes?\b[*_]{0,2}\s*:")
# `- [high|medium|low] TC-1: problem -> change`; one reviewer remark may cover several cases, as a list, as a range
# (`TC-2..TC-10:`, `TC-2 to TC-10:`) or as `all tests:`
_ISSUE = re.compile(
    r"^\s*[-*]\s*\[(?:high|medium|low)\]\s*"
    r"(?:all\s+(?:tests|test\s+cases|cases|files)|TC-\d+(?:\s*(?:,\s*and\b|,|\u2026|\.\.\.?|\u2013|\u2014|-|\b(?:to|through|and|и|по|до)\b)\s*(?:TC-)?\d+)*)"
    r"(?:\s*\([^()\n]{1,80}\))?\s*:\s*\S",  # `all tests (TC-1 to TC-20):`, `TC-4 (login):`
    re.IGNORECASE,
)
# `TC-1: covered|partial|missing - reason`
_TRACE = re.compile(r"^\s*[-*]?\s*(TC-\d+)\s*:\s*(covered|partial|missing)\s+[-\u2013\u2014]\s+\S")
# `- [high|medium|low] risk text`
_RISK = re.compile(r"^\s*[-*]\s*\[(?:high|medium|low)\]\s*\S")
# a plain sentence next to the risks: no bullet, no number and no severity, so it cannot be a risk written in a wrong shape
_REMARK = re.compile(r"^(?!\s*(?:[-*+\u2022]|\d+[.)])\s)(?!.*\b(?:high|medium|low)\b)\s*\S", re.IGNORECASE)
# `- base URL - used by TC-1, TC-2` (hyphen, en dash or em dash between the need and where it is used)
_MISSING_SPLIT = re.compile(r"\s+[-\u2013\u2014]\s+")
# the "used by" part names test cases (TC-n) or says that every test depends on the input
_MISSING_USERS = re.compile(r"\bTC-\d+\b|\ball\b", re.IGNORECASE)
# a line that only says `none`, with or without a bullet
_NONE_LINE = re.compile(r"^\s*(?:[-*]\s+)?none\.?\s*$", re.IGNORECASE)
# any numbered list line
_STEP = re.compile(r"^\s*\d+\.\s+\S")


def _lines(body: str) -> list[str]:
    """Non-blank lines of a section body."""
    return [line for line in body.splitlines() if line.strip()]


def _is_none(body: str) -> bool:
    """True when a section body is just `None` (case and trailing dot ignored): an allowed empty answer."""
    return body.strip().lower().rstrip(".") == "none"


def validate_review(output: str) -> list[str]:
    """Review contract: findings and questions in the required shapes with unique ids, and a verdict that starts with
    READY or NEEDS_CLARIFICATION and does not contradict an open `[blocker]` finding."""
    sec = sections(output)
    issues: list[str] = []
    findings = sec.get("findings", "")
    if findings and not _is_none(findings):
        bullets = [ln for ln in _lines(findings) if re.match(r"^\s*[-*]\s", ln)]
        if not bullets:
            issues.append("Findings: write one bullet per finding, or `None`")
        ids: list[str] = []
        for ln in bullets:
            if ids and _DETAIL.match(ln):
                continue
            if not _FINDING.match(ln):
                issues.append(f'Findings: not in the shape `- F-1 [blocker|major|minor] (R-2) "quote": problem` (several: `(R-2, R-3)`, a range: `(R-1 to R-7)`, text without an id: `(no id)`): {ln.strip()[:60]}')
            else:
                ids.append(re.search(r"F-\d+", ln, re.IGNORECASE).group(0).upper())
        if len(ids) != len(set(ids)):
            issues.append("Findings: finding ids must be unique")
    questions = sec.get("open questions", "")
    if questions and not _is_none(questions):
        qids: list[str] = []
        for ln in _lines(questions):
            if _QUESTION.match(ln):
                qids.append(re.search(r"Q-\d+", ln).group(0))
            elif re.match(r"^\s*(?:[-*]|\d+[.)])\s", ln) or re.match(r"^\s*Q-\d+\b", ln):
                issues.append(f"Open questions: not in the shape `- Q-1: question`: {ln.strip()[:60]}")
        if len(qids) != len(set(qids)):
            issues.append("Open questions: question ids must be unique")
    verdict_body = sec.get("verdict", "")
    verdict = verdict_word(verdict_body)
    if verdict_body and not verdict:
        issues.append("Verdict: the first word must be READY or NEEDS_CLARIFICATION")
    elif verdict == "READY" and re.search(r"\[blocker\]", findings, re.IGNORECASE):
        issues.append("Verdict: READY contradicts an open [blocker] finding")
    elif verdict == "NEEDS_CLARIFICATION" and not re.search(r"\[blocker\]", findings, re.IGNORECASE):
        issues.append("Verdict: NEEDS_CLARIFICATION needs at least one [blocker] finding; otherwise the verdict is READY")
    return issues


def validate_tasks(output: str) -> list[str]:
    """Tasks contract: one numbered line per task, each tracing back to a finding (F-n) or question (Q-n)."""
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
    """Test-model contract: unique TC ids, non-empty Steps / Expected / Postconditions / Covers per case, an allowed
    Priority / Level / Type / Technique, and a Coverage section that agrees with the cases in both directions (R-n -> TC-n and TC-n -> R-n)."""
    from .connectors.errors import ConfigError
    from .connectors.parse import CLASSIFICATION, parse_test_cases

    sec = sections(output)
    issues: list[str] = []
    try:
        cases = parse_test_cases(output)
    except ConfigError as exc:  # too many cases: an ordinary gate problem, so the agent can be asked for fewer
        return [f"Test cases: {exc}"]
    for heading in _CASE_HEADING.findall(sec.get("test cases", "")):
        if not _CASE_TITLE.match(heading):
            issues.append(f"Test cases: the heading must be `### TC-1: title`, otherwise the case is lost: {heading.strip()[:60]}")
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        issues.append("Test cases: test case ids must be unique")
    for c in cases:
        for name, ok in (("Steps", bool(c.steps)), ("Expected", bool(c.expected)), ("Postconditions", bool(c.postconditions)), ("Covers", bool(c.covers))):
            if not ok:
                issues.append(f"{c.id}: missing or empty '{name}' (Covers needs R-n ids, Postconditions the cleanup or `none`)")
        for name, allowed in CLASSIFICATION.items():
            if getattr(c, name) not in allowed:
                issues.append(f"{c.id}: the line `- {name.capitalize()}:` is missing or its value is not one of: {', '.join(allowed)}")
    coverage: dict[str, set[str]] = {}
    uncovered: set[str] = set()
    for ln in _lines(sec.get("coverage", "")):
        if _COVERAGE_NOTE.match(ln):
            continue
        m = _COVERAGE.match(ln)
        if not m:
            issues.append(f"Coverage: use `R-1: TC-1, TC-2` or `R-1: UNCOVERED` per line: {ln.strip()[:60]}")
            continue
        listed = coverage.setdefault(m.group(1), set())
        if m.group(2) == "UNCOVERED":
            uncovered.add(m.group(1))
        else:
            listed.update(re.findall(r"TC-\d+", m.group(2)))
    if sec.get("coverage") and not coverage and not issues:
        issues.append("Coverage: no line in the shape `R-1: TC-1`")
    known = set(ids)
    by_case = {c.id: set(c.covers) for c in cases}
    for r, listed in coverage.items():
        if r in uncovered and listed:
            issues.append(f"Coverage: {r} is both UNCOVERED and covered by {', '.join(sorted(listed))}")
        for tc in sorted(listed):
            if tc not in known:
                issues.append(f"Coverage: {r} lists {tc}, which is not a test case of this answer")
            elif r not in by_case[tc]:
                issues.append(f"Coverage: {r} lists {tc}, but {tc} does not have {r} in its Covers")
    if sec.get("coverage"):
        for c in cases:
            for r in c.covers:
                if r not in coverage:
                    issues.append(f"Coverage: {r} (covered by {c.id}) has no line in the Coverage section")
                elif c.id not in coverage[r]:
                    issues.append(f"Coverage: {c.id} covers {r} but the Coverage section does not list it")
    return issues


def _missing_lines(body: str) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """Split the `Missing inputs` body into (`none` lines, parsed `(what, where used)` pairs, malformed lines)."""
    nones, items, bad = [], [], []
    for ln in _lines(body):
        if _NONE_LINE.match(ln):
            nones.append(ln)
            continue
        parts = _MISSING_SPLIT.split(re.sub(r"^\s*[-*]\s+", "", ln).strip(), maxsplit=1)
        if re.match(r"^\s*[-*]\s", ln) and len(parts) == 2 and all(p.strip() for p in parts):
            items.append((parts[0].strip(), parts[1].strip()))
        else:
            bad.append(ln)
    return nones, items, bad


def missing_inputs(output: str) -> list[tuple[str, str]] | None:
    """The `## Missing inputs` section of the autotests answer as `[(what is needed, where it is used)]`.

    Returns `[]` for an explicit `none`, `None` when the section is absent; malformed lines are left out (the
    validator reports them)."""
    body = sections(output).get("missing inputs")
    return None if body is None else _missing_lines(body)[1]


def validate_missing_inputs(output: str) -> list[str]:
    """Autotests contract, second half: the answer says what the tests lacked, or `none`, and never leaves it out.

    Each line is `- <what is needed> - <where it is used>`; the second part names the test cases (TC-n) that depend
    on it or says `all`. `none` must stand alone. An absent or empty section is reported by the gate as a missing
    required heading, so it is not repeated here."""
    body = sections(output).get("missing inputs")
    if not body:
        return []
    nones, items, bad = _missing_lines(body)
    issues = [f"Missing inputs: use `- <what is needed> - <where it is used>` or `none`: {ln.strip()[:60]}" for ln in bad]
    issues += [
        f"Missing inputs: name the test cases (TC-n) that depend on it, or `all`: {what[:60]}"
        for what, used in items
        if not _MISSING_USERS.search(used)
    ]
    if nones and (items or bad):
        issues.append("Missing inputs: `none` cannot be combined with other lines")
    return issues


def validate_autotests_review(output: str) -> list[str]:
    """Autotests-review contract: issues as `[severity] TC-n: problem -> change` and one traceability line per case."""
    sec = sections(output)
    issues = []
    body = sec.get("issues", "")
    if body and not _is_none(body):
        for ln in _lines(body):
            if not _ISSUE.match(ln):
                issues.append(f"Issues: use `- [high|medium|low] TC-1: problem -> change` (several cases: `TC-1, TC-2:`, every test: `all tests:`): {ln.strip()[:60]}")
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
    """Report contract: risks carry a severity and next steps are a numbered list. A plain remark may follow the first risk."""
    sec = sections(output)
    issues = []
    risks = sec.get("risks", "")
    if risks and not _is_none(risks):
        found = False
        for ln in _lines(risks):
            if _RISK.match(ln):
                found = True
            elif not (found and _REMARK.match(ln)):
                issues.append(f"Risks: use `- [high|medium|low] risk (R-n or TC-n if it has a source)`: {ln.strip()[:60]}")
    steps = sec.get("next steps", "")
    for ln in _lines(steps):
        if not _STEP.match(ln):
            issues.append(f"Next steps: use a numbered list: {ln.strip()[:60]}")
    return issues
