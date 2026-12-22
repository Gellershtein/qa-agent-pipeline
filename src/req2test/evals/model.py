from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..agents import AGENTS


@dataclass(frozen=True)
class Case:
    """One evaluation case: requirements with known properties, and how to judge the agents' answer.

    A case with `variants` is metamorphic: the same requirements said differently must lead to the same
    verdict (see `relation`), so no exact expected text is needed.
    """

    id: str
    title: str
    requirements: str
    expect_outcome: str = "done"  # "done", "escalated", or alternatives such as "done|escalated"
    checks: tuple[dict, ...] = ()  # deterministic checks, see checks.py
    judge: tuple[dict, ...] = ()  # [{"should": "..."} | {"should_not": "..."}] for the model judge
    tags: tuple[str, ...] = field(default_factory=tuple)
    stop_after: str | None = None  # stop the pipeline after this agent id; saves model calls
    min_pass_rate: float | None = None  # share of repeated runs that must pass; None = 1.0 for one run, 0.8 for several
    variants: tuple[dict, ...] = ()  # [{"name": "...", "requirements": "..."}] for metamorphic cases
    relation: dict = field(default_factory=dict)  # {"same_verdict": true, "same_outcome": true, "terms_in_all": [...]}


def load_cases(directory: str | Path) -> list[Case]:
    agent_ids = {a.id for a in AGENTS}
    cases = []
    for path in sorted(Path(directory).glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        for key in ("id", "title", "requirements"):
            if not raw.get(key):
                raise ValueError(f"{path.name}: missing '{key}'")
        if raw.get("stop_after") not in (None, *agent_ids):
            raise ValueError(f"{path.name}: unknown stop_after {raw['stop_after']!r}")
        for v in raw.get("variants", []):
            if not v.get("name") or not v.get("requirements"):
                raise ValueError(f"{path.name}: every variant needs a name and requirements")
        cases.append(
            Case(
                id=raw["id"],
                title=raw["title"],
                requirements=raw["requirements"],
                expect_outcome=raw.get("expect_outcome", "done"),
                checks=tuple(raw.get("checks", [])),
                judge=tuple(raw.get("judge", [])),
                tags=tuple(raw.get("tags", [])),
                stop_after=raw.get("stop_after"),
                min_pass_rate=raw.get("min_pass_rate"),
                variants=tuple(raw.get("variants", [])),
                relation=raw.get("relation", {}),
            )
        )
    if not cases:
        raise ValueError(f"no *.json cases in {directory}")
    return cases
