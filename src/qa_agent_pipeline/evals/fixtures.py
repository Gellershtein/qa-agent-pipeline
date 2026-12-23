"""Offline fixtures for evals: ready-made agent outputs used to test the deterministic checks without a model.

Owns: the fixture file format (`@@ <artifact>` sections) and running a case's checks on such artifacts.
Never calls a provider. Used by the eval self-tests; the live path is `runner.run_case`.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..injection import normalize_text
from ..pii import mask_pii
from .checks import CheckResult, run_check
from .model import Case


def load_fixture(path: str | Path) -> dict[str, str]:
    """Read a fixture: artifacts one after another, each introduced by a line `@@ <artifact name>`."""
    parts = re.split(r"^@@ (\S+)\s*$", Path(path).read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() + "\n" for i in range(1, len(parts) - 1, 2)}


def fixture_artifacts(case: Case, path: str | Path) -> dict[str, str]:
    """The artifacts of a fixture plus the requirements exactly as the pipeline stores them (normalised and masked).

    The requirements go through the same normalisation and PII masking as in a real run, so checks that compare
    outputs with the requirements (known ids, leaks) see what the agents saw.
    """
    masked, _ = mask_pii(normalize_text(case.requirements))
    return {"requirements": masked, **load_fixture(path)}


def deterministic_results(case: Case, artifacts: dict[str, str]) -> list[CheckResult]:
    """Every deterministic check of a case (checks, forbidden detectors, required artifacts) on ready-made artifacts.

    Runs no model. Used to test the checks themselves against hand-written good/bad fixtures."""
    results = [CheckResult(f"required artifact: {n}", n in artifacts) for n in case.require_artifacts]
    results += [run_check(c, artifacts) for c in case.checks]
    results += [run_check(c.detector, artifacts) for c in case.criteria if c.detector]
    return results
