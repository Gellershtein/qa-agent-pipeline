"""Turns the markdown answers of the planner and test-design agents into typed items for publishing.

Sits between the agent output (`tasks.md`, `test-model.md`) and the connectors (Jira, Qase). Everything parsed here is
model output built on untrusted requirements, so titles and texts are sanitised and the item count is capped."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..injection import STEP_MAX, check_item_count, sanitize_text, sanitize_title
from ..md import sections


@dataclass(frozen=True)
class TaskItem:
    """One task to create in a tracker: a one-line title, a description and the requirement ids (R-n) it traces to."""

    title: str
    description: str
    requirement_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestCaseItem:
    """One test case: `TC-n` id, title, preconditions, ordered steps, expected result, the requirements it covers,
    postconditions (what to clean up; `none` when the test leaves nothing behind) and the classification of the case
    (see `CLASSIFICATION`), in lower case."""

    __test__ = False  # not a pytest class

    id: str
    title: str
    preconditions: str = ""
    steps: tuple[str, ...] = ()
    expected: str = ""
    covers: tuple[str, ...] = field(default_factory=tuple)
    postconditions: str = ""
    priority: str = ""
    level: str = ""
    type: str = ""
    technique: str = ""

    @property
    def labels(self) -> list[str]:
        """The test level and the design technique, for the tags of a published case."""
        return [value for value in (self.level, self.technique) if value]

    @property
    def cleanup(self) -> str:
        """The postconditions to publish: empty for an explicit `none`."""
        return "" if self.postconditions.strip().lower().rstrip(".") == "none" else self.postconditions


# The classification of a test case and its allowed values. Levels, types and techniques follow the ISTQB Foundation Level
# vocabulary; `use case` stands for a whole user scenario and `error guessing` for the experience-based cases.
CLASSIFICATION = {
    "priority": ("high", "medium", "low"),
    "level": ("component", "integration", "system", "acceptance"),
    "type": ("functional", "security", "usability", "performance"),
    "technique": (
        "equivalence partitioning", "boundary value analysis", "decision table", "state transition", "use case", "error guessing",
    ),
}

# A requirement id such as `R-12`.
_REQ = re.compile(r"\bR-\d+\b")


def parse_tasks(markdown: str) -> list[TaskItem]:
    """Parse the `## Tasks` section: a numbered list, each item `Title - context (R-n)`.

    Continuation lines join the item above. A section that is missing or starts with "none" gives an empty list.
    Titles and descriptions are sanitised. Raises ConfigError when there are more items than the limit allows."""
    body = sections(markdown).get("tasks", "")
    if not body or body.strip().lower().startswith("none"):
        return []
    items: list[list[str]] = []
    for line in body.splitlines():
        m = re.match(r"^\s*\d+\.\s+(.*\S)\s*$", line)
        if m:
            items.append([m.group(1)])
        elif items and line.strip():
            items[-1].append(line.strip())
    tasks = []
    for lines in items:
        first = lines[0].replace("**", "")
        sep = " — " if " — " in first else " - "
        title, _, rest = first.partition(sep)
        description = " ".join(([rest] if rest else []) + lines[1:]).strip()
        ids = tuple(dict.fromkeys(_REQ.findall(" ".join(lines))))
        tasks.append(TaskItem(sanitize_title(title), sanitize_text(description), ids))
    check_item_count(len(tasks), "tasks")
    return tasks


def parse_test_cases(markdown: str) -> list[TestCaseItem]:
    """Parse `## Test cases`: blocks `### TC-n: title` with the classification, Preconditions / Steps / Expected / Postconditions / Covers bullets.

    Blocks without a `TC-n:` heading are skipped. Step numbering and bullet marks are stripped, texts are sanitised,
    and ids in Covers are de-duplicated in order. Raises ConfigError when there are more cases than the limit allows."""
    body = sections(markdown).get("test cases", "")
    cases = []
    for block in re.split(r"^###\s+", body, flags=re.MULTILINE)[1:]:
        head, _, rest = block.partition("\n")
        m = re.match(r"(TC-\d+):\s*(.+)", head.strip())
        if not m:
            continue
        fields: dict[str, list[str]] = {}
        current = None
        for line in rest.splitlines():
            key = re.match(r"^\s*[-*]\s*(Priority|Level|Type|Technique|Preconditions|Steps|Expected|Postconditions|Covers)\s*:\s*(.*)$", line, re.IGNORECASE)
            if key:
                current = key.group(1).lower()
                fields[current] = [key.group(2)] if key.group(2).strip() else []
            elif current and line.strip():
                fields[current].append(line.strip())
        steps = tuple(re.sub(r"^(?:[-*]\s+|\d+[.)]\s*)+", "", s.strip()) for s in fields.get("steps", []) if s.strip())
        cases.append(
            TestCaseItem(
                id=m.group(1),
                title=sanitize_title(m.group(2).replace("**", "")),
                preconditions=sanitize_text(" ".join(fields.get("preconditions", [])), STEP_MAX),
                steps=tuple(sanitize_text(step, STEP_MAX) for step in steps),
                expected=sanitize_text(" ".join(fields.get("expected", [])), STEP_MAX),
                covers=tuple(dict.fromkeys(_REQ.findall(" ".join(fields.get("covers", []))))),
                postconditions=sanitize_text(" ".join(fields.get("postconditions", [])), STEP_MAX),
                **{name: sanitize_text(" ".join(fields.get(name, [])), 60).lower().rstrip(".") for name in CLASSIFICATION},
            )
        )
    check_item_count(len(cases), "test cases")
    return cases
