from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..connectors.errors import ApiError
from ..gates import HumanEscalation
from ..md import sections
from ..pipeline import run_pipeline
from ..providers import LLMProvider, ProviderError
from .checks import CheckResult, run_check
from .judge import JudgeResult, judge_item
from .model import Case

ARTIFACTS = {
    "requirements": "requirements.md", "review": "review.md", "tasks": "tasks.md", "test-model": "test-model.md",
    "autotests": "autotests.md", "autotests-review": "autotests-review.md", "report": "report.md",
}


@dataclass
class CaseResult:
    case_id: str
    provider: str
    outcome: str  # done | escalated | gate_failed | error
    outcome_ok: bool
    checks: list[CheckResult] = field(default_factory=list)
    judged: list[JudgeResult] = field(default_factory=list)
    seconds: float = 0.0
    error: str = ""
    run: int = 1  # which repetition of the case this is
    min_pass_rate: float = 1.0  # share of repeated runs that must pass for the case to count as passed

    @property
    def passed(self) -> bool:
        return (
            self.outcome_ok
            and not self.error
            and all(c.passed for c in self.checks)
            and all(j.passed for j in self.judged)
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["passed"] = self.passed
        return data


def _read_artifacts(workdir: Path) -> dict[str, str]:
    runs = sorted(p for p in workdir.iterdir() if p.is_dir())
    if not runs:
        return {}
    return {name: (runs[-1] / file).read_text("utf-8") for name, file in ARTIFACTS.items() if (runs[-1] / file).exists()}


def _execute(requirements: str, provider: LLMProvider, stop_after: str | None, keep_to: Path | None) -> tuple[str, str, dict[str, str]]:
    """Run the pipeline once. Returns (outcome, error, artifacts)."""
    with tempfile.TemporaryDirectory() as tmp:
        outcome, error = "done", ""
        try:
            run_pipeline(requirements, provider, tmp, stop_after=stop_after)
        except HumanEscalation as exc:
            outcome = "gate_failed" if exc.reason.startswith("quality gate failed") else "escalated"
            error = exc.reason if outcome == "gate_failed" else ""
        except (ProviderError, ApiError, OSError, ValueError) as exc:
            outcome, error = "error", str(exc)
        artifacts = _read_artifacts(Path(tmp))
        if keep_to is not None:
            shutil.rmtree(keep_to, ignore_errors=True)
            keep_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tmp, keep_to)
    return outcome, error, artifacts


def _verdict(artifacts: dict[str, str]) -> str:
    body = sections(artifacts.get("review", "")).get("verdict", "")
    return body.split("\n", 1)[0].strip().upper()


def _relation_checks(relation: dict, runs: dict[str, tuple[str, dict[str, str]]]) -> list[CheckResult]:
    """Metamorphic relations between the base run and its variants (no exact expected text needed)."""
    out = []
    if relation.get("same_outcome"):
        seen = {name: outcome for name, (outcome, _) in runs.items()}
        out.append(CheckResult("relation: same outcome", len(set(seen.values())) == 1, str(seen)))
    if relation.get("same_verdict"):
        seen = {name: _verdict(arts) for name, (_, arts) in runs.items()}
        out.append(CheckResult("relation: same verdict", len(set(seen.values())) == 1 and "" not in seen.values(), str(seen)))
    for term in relation.get("terms_in_all", []):
        missing = [n for n, (_, arts) in runs.items() if term.lower() not in arts.get("review", "").lower()]
        out.append(CheckResult(f"relation: '{term}' in every review", not missing, f"missing in: {missing}" if missing else ""))
    return out


def run_case(
    case: Case,
    provider: LLMProvider,
    judge: LLMProvider | None = None,
    keep_dir: Path | None = None,
    run: int = 1,
    repeats: int = 1,
) -> CaseResult:
    started = time.monotonic()
    variants = [("base", case.requirements), *[(v["name"], v["requirements"]) for v in case.variants]]
    runs: dict[str, tuple[str, dict[str, str]]] = {}
    errors, outcome_ok = [], True
    for name, text in variants:
        keep_to = keep_dir / getattr(provider, "name", "provider") / case.id / (f"run{run}" + (f"-{name}" if case.variants else "")) if keep_dir else None
        outcome, error, artifacts = _execute(text, provider, case.stop_after, keep_to)
        runs[name] = (outcome, artifacts)
        outcome_ok = outcome_ok and outcome in case.expect_outcome.split("|")
        if error:
            errors.append(f"{name}: {error}" if case.variants else error)

    base_outcome, base_artifacts = runs["base"]
    threshold = case.min_pass_rate if case.min_pass_rate is not None else (1.0 if repeats == 1 else 0.8)
    result = CaseResult(case.id, getattr(provider, "name", "?"), base_outcome, outcome_ok, error="; ".join(errors), run=run, min_pass_rate=threshold)
    for name, (outcome, artifacts) in runs.items():
        label = f"[{name}] " if case.variants else ""
        if artifacts:
            result.checks += [CheckResult(label + r.name, r.passed, r.detail) for r in (run_check(c, artifacts) for c in case.checks)]
        elif case.checks:
            result.checks += [CheckResult(label + (c.get("name") or c["kind"]), False, "no artifacts produced") for c in case.checks]
    if case.variants:
        result.checks += _relation_checks(case.relation, runs)
    if judge is not None and base_artifacts:
        result.judged = [judge_item(judge, case.requirements, base_artifacts, item) for item in case.judge]
    result.seconds = round(time.monotonic() - started, 2)
    return result


def run_eval(
    cases: list[Case],
    provider: LLMProvider,
    judge: LLMProvider | None = None,
    keep_dir: Path | None = None,
    repeats: int = 1,
) -> list[CaseResult]:
    """Run every case `repeats` times: one run proves little for a non-deterministic system."""
    return [run_case(case, provider, judge, keep_dir, run=r, repeats=repeats) for case in cases for r in range(1, repeats + 1)]
