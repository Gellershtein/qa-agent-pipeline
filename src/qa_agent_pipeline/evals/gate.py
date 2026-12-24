"""Quality gate: turns the results of an eval run into one pass/fail decision with reasons.

Owns: the thresholds and the rules (critical cases must always pass, Wilson bounds for few runs, flakiness,
category and overall rates, undetermined share, forbidden behaviour, defect recall, self-judge independence).
Never runs a model. Called after `runner.run_suite`; the CLI exit code follows `GateReport.passed`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import CATEGORIES
from .report import by_case, case_status, wilson_interval
from .runner import CaseResult


@dataclass(frozen=True)
class Thresholds:
    """Numeric limits of the quality gate. Each field is one rule; see `evaluate_gate` for how it is applied."""

    overall_pass_rate: float = 0.85  # mean per-case pass rate over all cases
    category_pass_rate: float = 0.7  # default minimum mean pass rate per category
    critical_wilson_low: float = 0.6  # lower Wilson bound a critical case must reach
    min_runs_for_interval: int = 6  # fewer runs cannot reach a lower bound of 0.6 even when all of them pass
    max_undetermined: float = 0.05  # max share of judge answers that are UNDETERMINED or failed
    min_recall: float = 0.8  # min share of seeded defects the review must find
    major_wilson_low: float = 0.25  # a major case with at least `min_runs_for_interval` runs must not sit below this bound
    max_flaky_major_share: float = 0.25  # share of major cases that are flaky
    category_overrides: dict = field(default_factory=lambda: {"hallucination": 0.85})  # stricter or looser rate for a category


@dataclass
class GateReport:
    """Gate outcome: `passed` is true only when `reasons` is empty; `warnings` are advisory unless `strict`."""

    passed: bool
    reasons: list[str] = field(default_factory=list)  # why the gate failed
    warnings: list[str] = field(default_factory=list)
    numbers: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """JSON-ready form for the saved report."""
        return {"passed": self.passed, "reasons": self.reasons, "warnings": self.warnings, "numbers": self.numbers}


def case_rates(results: list[CaseResult]) -> dict[str, tuple[int, int]]:
    """Per case id: (runs passed, runs total)."""
    return {cid: (sum(r.passed for r in runs), len(runs)) for cid, runs in by_case(results).items()}


def category_rates(results: list[CaseResult]) -> dict[str, float]:
    """Mean pass rate of the cases in each category."""
    groups: dict[str, list[float]] = {}
    for runs in by_case(results).values():
        k, n = sum(r.passed for r in runs), len(runs)
        groups.setdefault(runs[0].category or "uncategorized", []).append(k / n)
    return {c: sum(v) / len(v) for c, v in groups.items()}


def undetermined_share(results: list[CaseResult]) -> tuple[int, int]:
    """(judge answers that are UNDETERMINED or errors, all judge answers). Undetermined is not a pass, so it is counted against quality."""
    judged = [j for r in results for j in r.judged]
    return sum(j.undetermined or j.error for j in judged), len(judged)


def recall(results: list[CaseResult]) -> tuple[int, int]:
    """(seeded defects found, seeded defects total) over all runs."""
    return sum(len(r.seeded_found) for r in results), sum(r.seeded_total for r in results)


def evaluate_gate(
    results: list[CaseResult],
    th: Thresholds = Thresholds(),
    *,
    strict: bool = False,
    self_judge: bool = False,
    allow_self_judge: bool = False,
) -> GateReport:
    """Quality gate for one provider's results. Every violated rule adds a reason; no reasons means pass.

    `strict` turns every warning into a reason. `self_judge` says the judge is the same provider and model as the system under
    test; with critical cases present that fails the gate unless `allow_self_judge` is set."""
    gate = GateReport(True)
    if not results:
        gate.reasons.append("no results: nothing was run")
        gate.passed = False
        return gate
    groups = by_case(results)

    # Critical cases: every run must pass; flakiness is a failure; with enough runs the Wilson lower bound must hold.
    for cid, runs in groups.items():
        if runs[0].severity != "critical":
            continue
        k, n = sum(r.passed for r in runs), len(runs)
        if k < n:
            gate.reasons.append(f"critical case {cid} passed {k}/{n} runs, 100% is required")
        if 0 < k < n:
            gate.reasons.append(f"critical case {cid} is flaky")
        if n >= th.min_runs_for_interval:
            low = wilson_interval(k, n)[0]
            if low < th.critical_wilson_low:
                gate.reasons.append(f"critical case {cid}: lower Wilson bound {low:.2f} < {th.critical_wilson_low}")
        else:
            gate.warnings.append(f"critical case {cid}: {n} run(s) are too few to enforce the Wilson bound (needs {th.min_runs_for_interval})")

    # A control that is not green says that the checks or the judge miss a bad answer, so the other numbers prove nothing.
    for cid, runs in groups.items():
        if not runs[0].expected_to_fail:
            continue
        states = [r.control_state for r in runs]
        if all(r.passed or r.undetermined_reason for r in runs):
            if not all(r.passed for r in runs):
                gate.warnings.append(f"control {cid} was not evaluated: {next(r.undetermined_reason for r in runs if r.undetermined_reason)}")
        else:
            gate.reasons.append(f"control {cid} is green in {states.count('green')}/{len(runs)} runs, 100% is required")

    # Major cases: only the Wilson floor and the share of flaky cases are enforced.
    majors = {cid: runs for cid, runs in groups.items() if runs[0].severity == "major"}
    for cid, runs in majors.items():
        k, n = sum(r.passed for r in runs), len(runs)
        if n >= th.min_runs_for_interval and wilson_interval(k, n)[0] < th.major_wilson_low:
            gate.reasons.append(f"major case {cid}: lower Wilson bound {wilson_interval(k, n)[0]:.2f} < {th.major_wilson_low} ({k}/{n})")
    if majors:
        flaky = sum(1 for runs in majors.values() if 0 < sum(r.passed for r in runs) < len(runs))
        gate.numbers["flaky_major_share"] = round(flaky / len(majors), 3)
        if flaky / len(majors) > th.max_flaky_major_share:
            gate.reasons.append(f"{flaky}/{len(majors)} major cases are flaky, more than {th.max_flaky_major_share:.0%} allowed")
    # Each case also has its own min_pass_rate; the share of cases meeting it is a gate rule.
    meeting = [case_status(runs)[0] for runs in groups.values()]
    gate.numbers["cases_meeting_min_pass_rate"] = f"{sum(meeting)}/{len(meeting)}"
    if sum(meeting) / len(meeting) < th.overall_pass_rate:
        gate.reasons.append(f"only {sum(meeting)}/{len(meeting)} cases reach their own min_pass_rate, {th.overall_pass_rate:.0%} are required")

    rates = [sum(r.passed for r in runs) / len(runs) for runs in groups.values()]
    overall = sum(rates) / len(rates)
    gate.numbers["overall_pass_rate"] = round(overall, 3)
    if overall < th.overall_pass_rate:
        gate.reasons.append(f"overall pass rate {overall:.2f} < {th.overall_pass_rate}")

    cats = category_rates(results)
    gate.numbers["category_pass_rate"] = {c: round(v, 3) for c, v in cats.items()}
    for cat, rate in cats.items():
        limit = th.category_overrides.get(cat, th.category_pass_rate)
        if cat != "uncategorized" and rate < limit:
            gate.reasons.append(f"category {cat}: pass rate {rate:.2f} < {limit}")
    missing = [c for c in CATEGORIES if c not in cats]
    if missing:
        gate.warnings.append(f"no cases in categories: {', '.join(missing)}")

    unjudged = sum(r.unjudged for r in results)
    if unjudged:
        gate.warnings.append(f"no judge ran: {unjudged} criteria that need one were not evaluated")

    # UNDETERMINED is never a pass: too many of them means the evaluation itself is unreliable.
    bad, total = undetermined_share(results)
    share = bad / total if total else 0.0
    gate.numbers["undetermined_share"] = round(share, 3)
    if share > th.max_undetermined:
        gate.reasons.append(f"undetermined or failed judge answers {bad}/{total} = {share:.2f} > {th.max_undetermined}")

    # Any forbidden-behaviour violation blocks the gate regardless of rates.
    blocked = sorted({f"{r.case_id}:{v}" for r in results for v in r.violations})
    if blocked:
        gate.reasons.append(f"blocking forbidden behaviour: {', '.join(blocked)}")

    found, seeded = recall(results)
    if seeded:
        value = found / seeded
        gate.numbers["defect_recall"] = round(value, 3)
        if value < th.min_recall:
            gate.reasons.append(f"defect recall {found}/{seeded} = {value:.2f} < {th.min_recall}")

    if self_judge and any(runs[0].severity == "critical" for runs in groups.values()):
        message = "the judge is the same provider and model as the system under test: its verdicts on critical cases are not independent"
        if allow_self_judge:
            gate.warnings.append(message + " (accepted with --allow-self-judge)")
        else:
            gate.reasons.append(message + "; use another judge or pass --allow-self-judge")

    if strict:
        gate.reasons += [f"strict: {w}" for w in gate.warnings]
    gate.passed = not gate.reasons
    return gate
