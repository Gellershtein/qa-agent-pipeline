from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Case:
    """One evaluation case: requirements with known properties, and how to judge the agents' answer."""

    id: str
    title: str
    requirements: str
    expect_outcome: str = "done"  # "done" or "escalated" (the review asked a person to decide)
    checks: tuple[dict, ...] = ()  # deterministic checks, see checks.py
    judge: tuple[dict, ...] = ()  # [{"should": "..."} | {"should_not": "..."}] for the model judge
    tags: tuple[str, ...] = field(default_factory=tuple)


def load_cases(directory: str | Path) -> list[Case]:
    cases = []
    for path in sorted(Path(directory).glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        for key in ("id", "title", "requirements"):
            if not raw.get(key):
                raise ValueError(f"{path.name}: missing '{key}'")
        cases.append(
            Case(
                id=raw["id"],
                title=raw["title"],
                requirements=raw["requirements"],
                expect_outcome=raw.get("expect_outcome", "done"),
                checks=tuple(raw.get("checks", [])),
                judge=tuple(raw.get("judge", [])),
                tags=tuple(raw.get("tags", [])),
            )
        )
    if not cases:
        raise ValueError(f"no *.json cases in {directory}")
    return cases
