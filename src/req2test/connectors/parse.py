from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..md import sections


@dataclass(frozen=True)
class TaskItem:
    title: str
    description: str
    requirement_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestCaseItem:
    __test__ = False  # not a pytest class

    id: str
    title: str
    preconditions: str = ""
    steps: tuple[str, ...] = ()
    expected: str = ""
    covers: tuple[str, ...] = field(default_factory=tuple)


_REQ = re.compile(r"\bR-\d+\b")


def parse_tasks(markdown: str) -> list[TaskItem]:
    """Parse the `## Tasks` section: a numbered list, each item `Title - context (R-n)`."""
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
        tasks.append(TaskItem(title.strip()[:250], description, ids))
    return tasks


def parse_test_cases(markdown: str) -> list[TestCaseItem]:
    """Parse `## Test cases`: blocks `### TC-n: title` with Preconditions / Steps / Expected / Covers bullets."""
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
            key = re.match(r"^\s*[-*]\s*(Preconditions|Steps|Expected|Covers)\s*:\s*(.*)$", line, re.IGNORECASE)
            if key:
                current = key.group(1).lower()
                fields[current] = [key.group(2)] if key.group(2).strip() else []
            elif current and line.strip():
                fields[current].append(line.strip())
        steps = tuple(re.sub(r"^\d+[.)]\s*", "", s) for s in fields.get("steps", []) if s.strip())
        cases.append(
            TestCaseItem(
                id=m.group(1),
                title=m.group(2).strip().replace("**", ""),
                preconditions=" ".join(fields.get("preconditions", [])).strip(),
                steps=steps,
                expected=" ".join(fields.get("expected", [])).strip(),
                covers=tuple(dict.fromkeys(_REQ.findall(" ".join(fields.get("covers", []))))),
            )
        )
    return cases
