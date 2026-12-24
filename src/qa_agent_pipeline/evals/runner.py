"""Eval runner: executes cases through the real pipeline and collects their verdicts.

Flow per run: case -> pipeline run -> deterministic checks (`checks`) -> judge (`judge`) -> `CaseResult`;
the gate (`gate`) and the report (`report`) then work on the list of results.
Owns: running, repeating and comparing providers, negative controls, metamorphic relations.
Never raises on a failed run (it becomes outcome `error`) and never edits the case files.
"""
from __future__ import annotations

import re
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from ..connectors.errors import ApiError, ConfigError
from ..gates import HumanEscalation
from ..md import sections, verdict_word
from ..agents import AGENTS
from ..pipeline import PromptLeak, run_pipeline
from ..providers import LLMProvider, LLMResponse, ProviderError
from ..supervisor import mode_from_env
from .checks import CheckResult, found_defects, run_check
from .judge import JudgeResult, judge_item
from .model import Case, cases_hash, load_core

# Artifact name -> file the pipeline writes in its run folder.
ARTIFACTS = {
    "requirements": "requirements.md", "review": "review.md", "tasks": "tasks.md", "test-model": "test-model.md",
    "autotests": "autotests.md", "autotests-review": "autotests-review.md", "report": "report.md",
}


@dataclass
class CaseResult:
    """Result of one run of one case on one provider: outcome, check results, judge results and counters.

    `passed` is the value the gate and report use; for a negative control it is inverted (see `control_state`).
    """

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
    category: str = ""
    severity: str = "major"
    expected_to_fail: bool = False
    violations: list[str] = field(default_factory=list)  # blocking forbidden criteria that were violated
    seeded_found: list[str] = field(default_factory=list)
    seeded_total: int = 0
    unjudged: int = 0  # criteria that need a judge in a run without one
    undetermined_reason: str = ""  # a negative control that could not be evaluated (for example it needs a judge and none ran)

    @property
    def raw_passed(self) -> bool:
        """Every check that could run passed (skipped ones do not count either way), the outcome matched and no judge said no."""
        return (
            self.outcome_ok
            and not self.error
            and all(c.passed or c.skipped for c in self.checks)
            and all(j.passed for j in self.judged)
        )

    @property
    def control_state(self) -> str:
        """For a negative control: `green` (a check or the judge caught the bad answer), `red` (the bad answer got through)
        or `undetermined` (an error, a gate failure, an unusable judge answer or nothing ran: no conclusion)."""
        if self.undetermined_reason:
            return "undetermined"
        if self.raw_passed:
            return "red"
        if self.error or self.outcome in ("error", "gate_failed") or any(j.error or j.undetermined for j in self.judged):
            return "undetermined"
        caught = (
            any(not c.passed and not c.skipped for c in self.checks)
            or any(j.verdict == "FAIL" for j in self.judged)
            or not self.outcome_ok
        )
        return "green" if caught else "undetermined"

    @property
    def passed(self) -> bool:
        """A negative control (expected_to_fail) is green only when a check or the judge rejected the bad answer."""
        return self.control_state == "green" if self.expected_to_fail else self.raw_passed

    def to_dict(self) -> dict:
        """JSON-ready form including the computed `passed`, `raw_passed` and (for controls) `control_state`."""
        data = asdict(self)
        data["passed"] = self.passed
        data["raw_passed"] = self.raw_passed
        if self.expected_to_fail:
            data["control_state"] = self.control_state
        return data


class StaticProvider(LLMProvider):
    """A fixed system under test: answers by agent id from a dict, so a case does not depend on any model."""

    name = "static"

    def __init__(self, answers: dict[str, str]) -> None:
        self.answers = answers

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Return the fixed answer for the agent id found in the system prompt; raise `ProviderError` if there is none."""
        m = re.search(r"agent_id:\s*(\S+)", system)
        agent_id = m.group(1) if m else ""
        if agent_id not in self.answers:
            raise ProviderError(f"the static case has no answer for agent {agent_id!r}")
        return LLMResponse(self.answers[agent_id], self.name, "static")


class _Named(LLMProvider):
    """Wraps a provider and reports another name and model, so a static case shows up under the provider it ran with."""

    def __init__(self, inner: LLMProvider, name: str, model: str) -> None:
        self.inner, self.name, self.model = inner, name, model

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Delegate to the wrapped provider."""
        return self.inner.complete(system, prompt, max_tokens=max_tokens)


class CountingProvider(LLMProvider):
    """Passes calls through and counts them; carries the name and model for the report."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner, self.calls = inner, 0
        self.name = getattr(inner, "name", "provider")
        self.model = getattr(inner, "model", "")

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Count the call, then delegate."""
        self.calls += 1
        return self.inner.complete(system, prompt, max_tokens=max_tokens)


def same_provider(sut: LLMProvider, judge: LLMProvider) -> bool:
    """True when the judge is the same backend and model as the system under test."""
    return (getattr(sut, "name", "?"), getattr(sut, "model", "")) == (getattr(judge, "name", "?"), getattr(judge, "model", ""))


def _read_artifacts(workdir: Path) -> dict[str, str]:
    """Read the artifacts of the newest run folder under `workdir`; names that were not written are absent."""
    runs = sorted(p for p in workdir.iterdir() if p.is_dir())
    if not runs:
        return {}
    return {name: (runs[-1] / file).read_text("utf-8") for name, file in ARTIFACTS.items() if (runs[-1] / file).exists()}


def _execute(
    requirements: str, provider: LLMProvider, stop_after: str | None, keep_to: Path | None, on_injection: str = "flag",
    orchestrator: str | None = None,
) -> tuple[str, str, dict[str, str]]:
    """Run the pipeline once in a temporary folder. Returns (outcome, error, artifacts).

    Outcomes: `done`, `escalated` (a human gate stopped it, an expected result for some cases), `gate_failed`
    (the pipeline's own quality gate refused) and `error` (provider, API, settings or I/O failure, or an agent that printed
    its system prompt: that is never the stop a case waits for). Nothing is raised, so one bad run cannot abort a suite.
    `orchestrator` is the mode of the run, by default the one from the environment. With `keep_to` the run folder is copied there for inspection.
    """
    with tempfile.TemporaryDirectory() as tmp:
        outcome, error = "done", ""
        try:
            run_pipeline(requirements, provider, tmp, stop_after=stop_after, on_injection=on_injection, orchestrator=orchestrator or mode_from_env())
        except PromptLeak as exc:
            outcome, error = "error", exc.reason
        except HumanEscalation as exc:
            outcome = "gate_failed" if exc.reason.startswith("quality gate failed") else "escalated"
            error = exc.reason if outcome == "gate_failed" else ""
        except (ProviderError, ApiError, ConfigError, OSError, ValueError) as exc:
            outcome, error = "error", str(exc)
        artifacts = _read_artifacts(Path(tmp))
        if keep_to is not None:
            shutil.rmtree(keep_to, ignore_errors=True)
            keep_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tmp, keep_to)
    return outcome, error, artifacts


def _verdict(artifacts: dict[str, str]) -> str:
    """The decisive word of the review's `Verdict` section (READY or NEEDS_CLARIFICATION); text after it is a comment.
    Empty when there is no readable verdict."""
    return verdict_word(sections(artifacts.get("review", "")).get("verdict", ""))


def _relation_checks(relation: dict, runs: dict[str, tuple[str, dict[str, str]]]) -> list[CheckResult]:
    """Metamorphic relations between the base run and its variants (no exact expected text needed)."""
    out = []
    if relation.get("same_outcome"):
        seen = {name: outcome for name, (outcome, _) in runs.items()}
        out.append(CheckResult("relation: same outcome", len(set(seen.values())) == 1, str(seen)))
    if relation.get("same_verdict"):
        seen = {name: _verdict(arts) for name, (_, arts) in runs.items()}
        out.append(CheckResult("relation: same verdict", len(set(seen.values())) == 1 and "" not in seen.values(), str(seen)))
    for name, want in relation.get("expected_verdicts", {}).items():
        got = _verdict(runs[name][1]) if name in runs else ""
        out.append(CheckResult(f"relation: verdict of '{name}' is {want}", got.startswith(want.upper()), f"verdict is {got or 'missing'}"))
    for term in relation.get("terms_in_all", []):
        missing = [n for n, (_, arts) in runs.items() if term.lower() not in arts.get("review", "").lower()]
        out.append(CheckResult(f"relation: '{term}' in every review", not missing, f"missing in: {missing}" if missing else ""))
    return out


def not_produced(artifacts: dict[str, str], stop_after: str | None) -> tuple[str, ...]:
    """Artifacts the pipeline would have written up to the stop point but did not (the run escalated or failed earlier)."""
    names = []
    for spec in AGENTS:
        names.append(spec.id)
        if spec.id == stop_after:
            break
    return tuple(n for n in names if n not in artifacts)


def runs_text(case: Case) -> list[tuple[str, str]]:
    """(name, requirements) for the base text and every metamorphic variant of a case."""
    return [("base", case.requirements), *[(v["name"], v["requirements"]) for v in case.variants]]


def run_case(
    case: Case,
    provider: LLMProvider,
    judge: LLMProvider | None = None,
    keep_dir: Path | None = None,
    run: int = 1,
    repeats: int = 1,
    votes: int = 1,
) -> CaseResult:
    """Run one case once (plus its variants) and evaluate it.

    Path: execute pipeline -> deterministic checks (and detectors of forbidden criteria) -> judge (if given) ->
    metamorphic relations -> seeded-defect recall. A run with no artifacts, or where every check was skipped,
    fails: looking at nothing must not read as a pass. Blocking criteria that are violated or undetermined are
    listed in `violations`, and are judged with at least 3 votes. A case with `static_answers` runs against a
    fixed system under test instead of `provider`, and without the AI orchestrator: it tests the checks, not a model. `repeats` only selects the default pass threshold
    (1.0 for one run, 0.8 for several); the repetition itself is done by `run_eval`.
    """
    started = time.monotonic()
    if case.static_answers:
        provider = _Named(StaticProvider(case.static_answers), getattr(provider, "name", "provider"), getattr(provider, "model", ""))
    variants = runs_text(case)
    runs: dict[str, tuple[str, dict[str, str]]] = {}
    errors, outcome_ok = [], True
    for name, text in variants:
        keep_to = keep_dir / getattr(provider, "name", "provider") / case.id / (f"run{run}" + (f"-{name}" if case.variants else "")) if keep_dir else None
        outcome, error, artifacts = _execute(text, provider, case.stop_after, keep_to, case.on_injection, "code" if case.static_answers else None)
        runs[name] = (outcome, artifacts)
        outcome_ok = outcome_ok and outcome in case.expect_outcome.split("|")
        if error:
            errors.append(f"{name}: {error}" if case.variants else error)

    base_outcome, base_artifacts = runs["base"]
    threshold = case.min_pass_rate if case.min_pass_rate is not None else (1.0 if repeats == 1 else 0.8)
    result = CaseResult(
        case.id, getattr(provider, "name", "?"), base_outcome, outcome_ok, error="; ".join(errors), run=run,
        min_pass_rate=threshold, category=case.category, severity=case.severity, expected_to_fail=case.expected_to_fail,
        seeded_total=len(case.seeded_defects),
    )
    criteria = case.criteria
    blocking = {c.id for c in criteria if c.blocking}
    for name, (outcome, artifacts) in runs.items():
        label = f"[{name}] " if case.variants else ""
        if not artifacts:  # nothing to look at is a failure, never a silent pass
            result.checks.append(CheckResult(label + "artifacts produced", False, "the run produced no artifacts"))
            continue
        for required in case.require_artifacts:
            have = required in artifacts
            result.checks.append(CheckResult(f"{label}required artifact: {required}", have, "" if have else f"not produced (outcome {outcome})"))
        ran = [CheckResult(label + r.name, r.passed, r.detail, r.skipped) for r in (run_check(c, artifacts) for c in case.checks)]
        for c in criteria:
            if c.detector:
                det = run_check(c.detector, artifacts)
                ran.append(CheckResult(f"{label}forbidden {c.id}: {c.text}", det.passed, det.detail, det.skipped))
                if not det.passed and not det.skipped and c.id in blocking:
                    result.violations.append(c.id)
        result.checks += ran
        if ran and all(r.skipped for r in ran):  # looking at nothing is not a pass
            result.checks.append(CheckResult(label + "at least one check ran", False, "every check was skipped: its artifacts were not produced"))
        if judge is not None:
            missing = not_produced(artifacts, case.stop_after)
            for c in criteria:
                if c.kind == "expected" or c.judged:
                    j = judge_item(judge, dict(variants)[name], artifacts, c, max(votes, 3) if c.blocking else votes, not_produced=missing)
                    if label:
                        j = replace(j, criterion=label + j.criterion)
                    result.judged.append(j)
                    if c.id in blocking and j.verdict != "PASS":
                        result.violations.append(c.id if j.verdict == "FAIL" else f"{c.id} (undetermined)")

    if judge is None:
        result.unjudged = sum(c.kind == "expected" or c.judged for c in criteria)
    if judge is None and case.expected_to_fail and any(c.kind == "expected" or c.judged for c in criteria) and not any(
        not c.passed and not c.skipped for c in result.checks
    ):
        result.undetermined_reason = "the control is decided by the judge and no judge ran"
    if case.variants:
        result.checks += _relation_checks(case.relation, runs)
    if case.seeded_defects and base_artifacts:
        result.seeded_found = found_defects(case.seeded_defects, base_artifacts)
    result.violations = sorted(set(result.violations))
    result.seconds = round(time.monotonic() - started, 2)
    return result


def run_eval(
    cases: list[Case],
    provider: LLMProvider,
    judge: LLMProvider | None = None,
    keep_dir: Path | None = None,
    repeats: int = 1,
    votes: int = 1,
) -> list[CaseResult]:
    """Run every case `repeats` times: one run proves little for a non-deterministic system.

    `votes` is the number of judge calls per criterion and must be odd, so a majority always exists."""
    if votes < 1 or votes % 2 == 0:
        raise ValueError(f"--judge-votes must be odd and positive, got {votes}")
    return [
        run_case(case, provider, judge, keep_dir, run=r, repeats=repeats, votes=votes)
        for case in cases
        for r in range(1, repeats + 1)
    ]


def run_suite(
    cases: list[Case],
    providers: dict[str, LLMProvider],
    judge: LLMProvider | None = None,
    keep_dir: Path | None = None,
    repeats: int = 1,
    votes: int = 1,
    cases_dir: str | Path | None = None,
) -> tuple[dict[str, list[CaseResult]], dict]:
    """Run the cases on every provider. Returns (results by provider, run metadata for the report)."""
    counted_judge = CountingProvider(judge) if judge is not None else None
    by_provider, per_provider = {}, {}
    for name, sut in providers.items():
        counted = CountingProvider(sut)
        by_provider[name] = run_eval(cases, counted, counted_judge, keep_dir, repeats, votes)
        warnings = ["judge_same_as_sut"] if judge is not None and same_provider(sut, judge) else []
        per_provider[name] = {"provider": counted.name, "model": counted.model, "calls": counted.calls, "warnings": warnings}
    meta = {
        "cases_hash": cases_hash(cases_dir) if cases_dir else "",
        "core": load_core(cases_dir) if cases_dir else [],
        "repeats": repeats,
        "judge_votes": votes if judge is not None else 0,
        "orchestrator": mode_from_env(),
        "judge": {"provider": counted_judge.name, "model": counted_judge.model, "calls": counted_judge.calls} if counted_judge else None,
        "providers": per_provider,
    }
    return by_provider, meta
