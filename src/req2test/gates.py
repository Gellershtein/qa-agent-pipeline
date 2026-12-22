from __future__ import annotations

import re
from dataclasses import dataclass, field

from .agents import AgentSpec
from .md import duplicate_headings, verdict_word
from .md import sections as _sections


class HumanEscalation(Exception):
    """The pipeline must stop and hand the decision to a person."""

    def __init__(self, step: str, reason: str) -> None:
        super().__init__(f"[{step}] {reason}")
        self.step = step
        self.reason = reason


@dataclass
class GateResult:
    passed: bool
    issues: list[str] = field(default_factory=list)


def check_gate(spec: AgentSpec, output: str) -> GateResult:
    """Deterministic quality gate: every required section exists and is not empty."""
    sections = _sections(output)
    issues = []
    repeated = set(duplicate_headings(output))
    for heading in spec.required_headings:
        if heading.lower() in repeated:
            issues.append(f"section '## {heading}' appears more than once")
            continue
        body = sections.get(heading.lower())
        if body is None:
            issues.append(f"missing section '## {heading}'")
        elif not body:
            issues.append(f"section '## {heading}' is empty")
        elif heading in spec.section_formats and not re.search(spec.section_formats[heading], body, re.MULTILINE):
            issues.append(f"section '## {heading}' does not follow the required format")
    if spec.validator:
        issues.extend(spec.validator(output))
    return GateResult(not issues, issues)


_BLOCKER = re.compile(r"\[blocker\]", re.IGNORECASE)


def needs_human(spec: AgentSpec, output: str) -> str | None:
    """Return the reason when the run must stop for a person.

    The model's verdict is not trusted on its own: an unreadable verdict stops the run, and so does an open
    `[blocker]` finding next to a READY verdict."""
    if not spec.blocking_heading:
        return None
    sections = _sections(output)
    verdict = verdict_word(sections.get(spec.blocking_heading.lower(), ""))
    if verdict == "NEEDS_CLARIFICATION":
        return f"{spec.id}: verdict is NEEDS_CLARIFICATION"
    if verdict != "READY":
        return f"{spec.id}: the verdict is missing or is neither READY nor NEEDS_CLARIFICATION"
    if spec.blocker_heading and _BLOCKER.search(sections.get(spec.blocker_heading.lower(), "")):
        return f"{spec.id}: an open [blocker] finding contradicts the READY verdict"
    return None
