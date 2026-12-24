"""Counts taken from the artifacts of a run by code, so that no number in the report depends on a model's counting.

Role in the flow: `pipeline` gives the table to the reporting agent as input and appends it to `report.md`.
Pure functions, no I/O.
"""

from __future__ import annotations

import re

from .autotests import extract_files
from .connectors.parse import CLASSIFICATION
from .contracts import missing_inputs
from .md import sections, verdict_word

_FINDING = re.compile(r"^\s*[-*]\s*F-\d+\s*\[(blocker|major|minor)\]", re.MULTILINE | re.IGNORECASE)
_QUESTION = re.compile(r"^\s*[-*]\s*Q-\d+\s*:", re.MULTILINE)
_TASK = re.compile(r"^\s*\d+\.\s+\S", re.MULTILINE)
_CASE = re.compile(r"^###\s+TC-\d+\b", re.MULTILINE)
_COVERAGE = re.compile(r"^\s*[-*]?\s*(R-\d+)\s*:\s*(UNCOVERED|TC-\d+)", re.MULTILINE)
_ISSUE = re.compile(r"^\s*[-*]\s*\[(high|medium|low)\]", re.MULTILINE | re.IGNORECASE)
# A line of the requirements that starts with its number, after list, heading, table or bold marks.
_REQUIREMENT = re.compile(r"^[\s#>*|`_\[(-]*(?:\d+[.)]\s*)?[*`_]*(R-\d+)\b", re.MULTILINE)
_TRACE = re.compile(r"^\s*[-*]?\s*TC-\d+\s*:\s*(covered|partial|missing)\b", re.MULTILINE)
NOT_PRODUCED = "not produced"


def _split(found: list[str], names: tuple[str, ...]) -> str:
    """`5 (blocker 0, major 3, minor 2)`: the total and how many of each kind."""
    found = [f.lower() for f in found]
    return f"{len(found)} ({', '.join(f'{n} {found.count(n)}' for n in names)})"


def _by(name: str, cases: str) -> str:
    """`high 3, low 1`: how many cases have each value of a classification field; values that do not occur are left out."""
    found = [v.strip().lower().rstrip(".") for v in re.findall(rf"^\s*[-*]\s*{name}\s*:\s*(.+)$", cases, re.MULTILINE | re.IGNORECASE)]
    return ", ".join(f"{value} {found.count(value)}" for value in CLASSIFICATION[name] if value in found) or "none"


def count_rows(outputs: dict[str, str], requirements: str = "") -> list[tuple[str, str]]:
    """`(what, value)` rows for the agent answers in `outputs` (agent id -> text); an absent answer is `not produced`.

    Coverage is measured against the numbered lines of `requirements`, so a requirement the model left out counts as
    uncovered. Without numbers in the text only the requirements named by the model can be counted."""
    def section(agent: str, heading: str) -> str:
        return sections(outputs.get(agent, "")).get(heading, "")

    coverage: dict[str, bool] = {}
    for requirement, first in _COVERAGE.findall(section("test-model", "coverage")):
        coverage[requirement] = coverage.get(requirement, False) or first != "UNCOVERED"
    for requirement in _REQUIREMENT.findall(requirements):
        coverage.setdefault(requirement, False)
    # a number the text does not have anywhere was made up by the model and covers nothing
    known = set(re.findall(r"\bR-\d+\b", requirements)) if _REQUIREMENT.search(requirements) else set(coverage)
    unknown = [r for r in coverage if r not in known]
    coverage = {r: covered for r, covered in coverage.items() if r in known}
    uncovered = [r for r, covered in coverage.items() if not covered]
    rows = [
        ("review", "Review verdict", verdict_word(section("review", "verdict"))),
        ("review", "Review findings", _split(_FINDING.findall(section("review", "findings")), ("blocker", "major", "minor"))),
        ("review", "Open questions", str(len(_QUESTION.findall(section("review", "open questions"))))),
        ("tasks", "Tasks", str(len(_TASK.findall(section("tasks", "tasks"))))),
        ("test-model", "Test cases", str(len(_CASE.findall(section("test-model", "test cases"))))),
        *(("test-model", f"Test cases by {name}", _by(name, section("test-model", "test cases"))) for name in ("priority", "level", "technique")),
        ("test-model", "Requirements covered", f"{len(coverage) - len(uncovered)} of {len(coverage)}"),
        ("test-model", "Uncovered requirements", ", ".join(uncovered) or "none"),
        *([("test-model", "Unknown requirements", ", ".join(unknown))] if unknown else []),
        ("autotests", "Test files", str(len(extract_files(outputs.get("autotests", ""))))),
        ("autotests", "Missing inputs", str(len(missing_inputs(outputs.get("autotests", "")) or []))),
        ("autotests-review", "Autotest review issues", _split(_ISSUE.findall(section("autotests-review", "issues")), ("high", "medium", "low"))),
        ("autotests-review", "Traceability of test cases",
         _split(_TRACE.findall(section("autotests-review", "traceability")), ("covered", "partial", "missing"))),
    ]
    return [(what, value if agent in outputs else NOT_PRODUCED) for agent, what, value in rows]


def counts_table(outputs: dict[str, str], requirements: str = "") -> str:
    """The rows as a Markdown table."""
    return "\n".join(["| Item | Count |", "|---|---|", *(f"| {what} | {value} |" for what, value in count_rows(outputs, requirements))])
