from __future__ import annotations

import re
from dataclasses import dataclass, field

from .agents import AgentSpec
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
    for heading in spec.required_headings:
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


def needs_human(spec: AgentSpec, output: str) -> str | None:
    """Return the reason when the agent's output asks for a human decision."""
    if not spec.blocking_heading:
        return None
    body = _sections(output).get(spec.blocking_heading.lower(), "")
    if body.split("\n", 1)[0].strip().upper().startswith("NEEDS_CLARIFICATION"):
        return f"{spec.id}: verdict is NEEDS_CLARIFICATION"
    return None
