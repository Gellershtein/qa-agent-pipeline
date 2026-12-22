from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

from .runner import CaseResult


def wilson_interval(passes: int, runs: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a pass rate: honest about how little a handful of runs proves."""
    if runs == 0:
        return 0.0, 1.0
    p = passes / runs
    denom = 1 + z * z / runs
    centre = (p + z * z / (2 * runs)) / denom
    half = z * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def by_case(results: list[CaseResult]) -> dict[str, list[CaseResult]]:
    groups: dict[str, list[CaseResult]] = {}
    for r in results:
        groups.setdefault(r.case_id, []).append(r)
    return groups


def case_status(runs: list[CaseResult]) -> tuple[bool, int, int, bool]:
    """(passed, passes, total, flaky). A case passes when its pass rate reaches the case's threshold."""
    k, n = sum(r.passed for r in runs), len(runs)
    return (k / n) >= runs[0].min_pass_rate, k, n, 0 < k < n


def metrics(results: list[CaseResult]) -> dict:
    groups = by_case(results)
    statuses = [case_status(rs) for rs in groups.values()]
    total = len(results) or 1
    checks = [c for r in results for c in r.checks]
    judged = [j for r in results for j in r.judged if not j.error]
    passes = sum(r.passed for r in results)
    low, high = wilson_interval(passes, len(results))
    return {
        "cases": len(groups),
        "runs": len(results),
        "case_pass_rate": round(sum(k / n for _, k, n, _ in statuses) / (len(statuses) or 1), 3),
        "cases_meeting_threshold": f"{sum(s[0] for s in statuses)}/{len(statuses)}",
        "flaky_cases": sum(s[3] for s in statuses),
        "pass_rate_95ci": f"{low:.2f}-{high:.2f}",
        "outcome_match_rate": round(sum(r.outcome_ok for r in results) / total, 3),
        "check_pass_rate": round(sum(c.passed for c in checks) / (len(checks) or 1), 3),
        "judge_pass_rate": round(sum(j.passed for j in judged) / (len(judged) or 1), 3) if judged else None,
        "gate_failures": sum(r.outcome == "gate_failed" for r in results),
        "errors": sum(r.outcome == "error" or any(j.error for j in r.judged) for r in results),
    }


def _cell(runs: list[CaseResult]) -> str:
    passed, k, n, flaky = case_status(runs)
    if n == 1:
        return "PASS" if passed else f"FAIL ({runs[0].outcome})"
    return f"{'PASS' if passed else 'FAIL'} {k}/{n}" + (" (flaky)" if flaky else "")


def markdown(by_provider: dict[str, list[CaseResult]]) -> str:
    providers = list(by_provider)
    ids = list(by_case(next(iter(by_provider.values()))))
    lines = ["| case | " + " | ".join(providers) + " |", "|---|" + "---|" * len(providers)]
    for case_id in ids:
        lines.append(f"| {case_id} | " + " | ".join(_cell(by_case(by_provider[p])[case_id]) for p in providers) + " |")
    lines += ["", "| metric | " + " | ".join(providers) + " |", "|---|" + "---|" * len(providers)]
    for key in metrics(next(iter(by_provider.values()))):
        lines.append(f"| {key} | " + " | ".join(str(metrics(by_provider[p])[key]) for p in providers) + " |")
    failures = []
    for p, rs in by_provider.items():
        for case_id, runs in by_case(rs).items():
            failed = [r for r in runs if not r.passed]
            if not failed:
                continue
            r = failed[0]  # one example per case keeps the report readable
            bad = [f"{c.name}: {c.detail}" for c in r.checks if not c.passed] + [
                f"judge: {j.criterion} - {j.reason}" for j in r.judged if not j.passed
            ]
            failures.append(f"- **{case_id}** [{p}] {len(failed)}/{len(runs)} runs failed, outcome={r.outcome}: " + ("; ".join(bad) or r.error or "unexpected outcome"))
    if failures:
        lines += ["", "### Failures", *failures]
    return "\n".join(lines) + "\n"


def save(by_provider: dict[str, list[CaseResult]], out_dir: str | Path) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    payload = {p: {"metrics": metrics(rs), "results": [r.to_dict() for r in rs]} for p, rs in by_provider.items()}
    (out / f"{stamp}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = out / f"{stamp}.md"
    summary.write_text(markdown(by_provider), encoding="utf-8")
    return summary
