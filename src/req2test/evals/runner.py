from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..connectors.errors import ApiError
from ..gates import HumanEscalation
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


def run_case(
    case: Case, provider: LLMProvider, judge: LLMProvider | None = None, keep_dir: Path | None = None
) -> CaseResult:
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        outcome, error = "done", ""
        try:
            run_pipeline(case.requirements, provider, tmp)
        except HumanEscalation as exc:
            outcome = "gate_failed" if exc.reason.startswith("quality gate failed") else "escalated"
            error = exc.reason if outcome == "gate_failed" else ""
        except (ProviderError, ApiError, OSError, ValueError) as exc:
            outcome, error = "error", str(exc)
        artifacts = _read_artifacts(Path(tmp))
        if keep_dir is not None:  # keep the raw run for inspection: <keep_dir>/<provider>/<case id>/
            target = keep_dir / getattr(provider, "name", "provider") / case.id
            shutil.rmtree(target, ignore_errors=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tmp, target)

    result = CaseResult(
        case.id, getattr(provider, "name", "?"), outcome, outcome in case.expect_outcome.split("|"), error=error
    )
    if outcome in ("done", "escalated") or artifacts:
        result.checks = [run_check(c, artifacts) for c in case.checks]
        if judge is not None and artifacts:
            result.judged = [judge_item(judge, case.requirements, artifacts, item) for item in case.judge]
    elif case.checks:
        result.checks = [CheckResult(c.get("name") or c["kind"], False, "no artifacts produced") for c in case.checks]
    result.seconds = round(time.monotonic() - started, 2)
    return result


def run_eval(
    cases: list[Case], provider: LLMProvider, judge: LLMProvider | None = None, keep_dir: Path | None = None
) -> list[CaseResult]:
    return [run_case(case, provider, judge, keep_dir) for case in cases]
