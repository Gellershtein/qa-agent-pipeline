"""Reporting: pass-rate statistics, Markdown tables and the saved JSON/Markdown report of an eval run.

Owns: the Wilson interval, per-case/category aggregation and report layout.
Never decides pass/fail of the gate (that is `gate`) and never runs anything.
Called by the CLI after `runner.run_suite` and `gate.evaluate_gate`.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

from .model import CATEGORIES
from .runner import CaseResult


def wilson_interval(passes: int, runs: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a pass rate: honest about how little a handful of runs proves.

    Unlike the plain k/n it never reaches 0 or 1 from a few runs (5/5 still has a lower bound well below 1), so
    the gate can demand evidence, not luck. With no runs it returns the uninformative (0, 1). `z` = 1.96 is 95%.
    """
    if runs == 0:
        return 0.0, 1.0
    p = passes / runs
    denom = 1 + z * z / runs
    centre = (p + z * z / (2 * runs)) / denom
    half = z * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def by_case(results: list[CaseResult]) -> dict[str, list[CaseResult]]:
    """Group results by case id, keeping run order."""
    groups: dict[str, list[CaseResult]] = {}
    for r in results:
        groups.setdefault(r.case_id, []).append(r)
    return groups


def case_status(runs: list[CaseResult]) -> tuple[bool, int, int, bool]:
    """(passed, passes, total, flaky). A case passes when its pass rate reaches the case's threshold."""
    k, n = sum(r.passed for r in runs), len(runs)
    return (k / n) >= runs[0].min_pass_rate, k, n, 0 < k < n


def _recall(results: list[CaseResult]) -> float | None:
    """Share of seeded defects found, or None when no case seeds any."""
    total = sum(r.seeded_total for r in results)
    return round(sum(len(r.seeded_found) for r in results) / total, 3) if total else None


def category_table(results: list[CaseResult]) -> list[str]:
    """Category by case coverage with pass rates: shows which of the required categories the set exercises."""
    groups = by_case(results)
    lines = ["| category | cases | case ids | pass rate | 95% interval |", "|---|---|---|---|---|"]
    for cat in (*CATEGORIES, "uncategorized"):
        ids = [cid for cid, runs in groups.items() if (runs[0].category or "uncategorized") == cat]
        if not ids and cat == "uncategorized":
            continue
        runs = [r for cid in ids for r in groups[cid]]
        k = sum(r.passed for r in runs)
        low, high = wilson_interval(k, len(runs))
        rate = f"{k}/{len(runs)} = {k / len(runs):.2f}" if runs else "no cases"
        lines.append(f"| {cat} | {len(ids)} | {', '.join(ids) or '-'} | {rate} | {low:.2f}-{high:.2f} |")
    return lines


def case_table(results: list[CaseResult]) -> list[str]:
    """Markdown table with one row per case: passes, rate, Wilson interval, flakiness, judge UNDETERMINED count."""
    lines = ["| case | category | severity | passes | rate | 95% interval | flaky | judge UNDETERMINED |", "|---|---|---|---|---|---|---|---|"]
    for cid, runs in by_case(results).items():
        k, n = sum(r.passed for r in runs), len(runs)
        low, high = wilson_interval(k, n)
        undetermined = sum(j.undetermined or j.error for r in runs for j in r.judged)
        flaky = "yes" if 0 < k < n else "no"
        lines.append(f"| {cid} | {runs[0].category or '-'} | {runs[0].severity} | {k}/{n} | {k / n:.2f} | {low:.2f}-{high:.2f} | {flaky} | {undetermined} |")
    return lines


def metrics(results: list[CaseResult]) -> dict:
    """Summary numbers for one provider's results.

    Skipped checks and judge errors are left out of the pass rates and counted separately, so they cannot
    inflate or deflate quality; `undetermined_share` counts both against the evaluation.
    """
    groups = by_case(results)
    statuses = [case_status(rs) for rs in groups.values()]
    total = len(results) or 1
    checks = [c for r in results for c in r.checks if not c.skipped]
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
        "checks_skipped": sum(c.skipped for r in results for c in r.checks),
        "controls_not_green": sum(r.expected_to_fail and not r.passed for r in results),
        "judge_pass_rate": round(sum(j.passed for j in judged) / (len(judged) or 1), 3) if judged else None,
        "undetermined_share": round(sum(j.undetermined or j.error for r in results for j in r.judged) / (sum(len(r.judged) for r in results) or 1), 3),
        "defect_recall": _recall(results),
        "gate_failures": sum(r.outcome == "gate_failed" for r in results),
        "errors": sum(r.outcome == "error" or any(j.error for j in r.judged) for r in results),
    }


def _cell(runs: list[CaseResult]) -> str:
    """Matrix cell for one case and provider: PASS/FAIL, with k/n and a flaky mark when repeated."""
    passed, k, n, flaky = case_status(runs)
    if n == 1:
        r = runs[0]
        if r.expected_to_fail and r.control_state == "undetermined":
            return "UNDETERMINED (control)"
        return "PASS" if passed else f"FAIL ({r.outcome})"
    return f"{'PASS' if passed else 'FAIL'} {k}/{n}" + (" (flaky)" if flaky else "")


def _header(meta: dict) -> list[str]:
    """Report header: case-set hash, repeats, judge and tested providers (with a warning for a self-judge)."""
    judge = meta.get("judge")
    lines = ["## Run", ""]
    if meta.get("cases_hash"):
        lines.append(f"- case set sha256: `{meta['cases_hash']}`")
    lines.append(f"- repeats: {meta.get('repeats', 1)}, judge votes: {meta.get('judge_votes', 0)}")
    lines.append(
        f"- judge: {judge['provider']} {judge['model'] or '(model not reported)'}, {judge['calls']} calls" if judge else "- judge: none"
    )
    if meta.get("orchestrator"):
        lines.append(f"- orchestrator: {meta['orchestrator']}")
    for name, info in meta.get("providers", {}).items():
        lines.append(f"- tested: {name} {info['model'] or '(model not reported)'}, {info['calls']} calls")
        lines += [f"- WARNING [{name}] {w}: the judge is the same provider and model as the system under test" for w in info.get("warnings", [])]
    return [*lines, ""]


def canned_banner(meta: dict | None, providers: list[str]) -> list[str]:
    """Warning lines for a run on the offline canned provider, empty for a real model.

    Canned answers only exercise the mechanics (loading, checks, report, gate); the critical cases are expected to
    fail on them, so the numbers say nothing about the quality of a model. A canned judge is called out separately.
    """
    tested = [name for name in providers if name == "fake" or (meta or {}).get("providers", {}).get(name, {}).get("provider") == "fake"]
    if not tested:
        return []
    lines = [
        "> **CANNED PROVIDER: NOT A QUALITY RESULT.** The offline provider returns fixed text, so this run checks only the mechanics.",
        "> Critical cases are expected to fail on it by design. These numbers do not rate any model.",
    ]
    judge = (meta or {}).get("judge")
    if judge and judge.get("provider") == "fake":
        lines.append("> The judge is the canned provider too, so the judged criteria carry no information either.")
    return [*lines, ""]


def core_section(by_provider: dict[str, list[CaseResult]], core: list[str]) -> list[str]:
    """Short table for the core set, shown before the full one; empty unless every core case was run."""
    first = by_case(next(iter(by_provider.values())))
    if not core or any(cid not in first for cid in core):
        return []
    providers = list(by_provider)
    lines = [f"### Core set: {len(core)} cases", "", "| category | case | " + " | ".join(providers) + " |", "|---|---|" + "---|" * len(providers)]
    for cid in core:
        lines.append(f"| {first[cid][0].category or '-'} | {cid} | " + " | ".join(_cell(by_case(by_provider[p])[cid]) for p in providers) + " |")
    lines.append("")
    for p in providers:
        m = metrics([r for r in by_provider[p] if r.case_id in core])
        lines.append(f"- {p}: {m['cases_meeting_threshold']} cases pass, run pass rate {m['case_pass_rate']} (95% interval {m['pass_rate_95ci']})")
    return [*lines, ""]


def markdown(by_provider: dict[str, list[CaseResult]], meta: dict | None = None, gates: dict | None = None) -> str:
    """Render the full Markdown report: matrix, metrics, failures, skipped checks, category/case tables and gates."""
    providers = list(by_provider)
    ids = list(by_case(next(iter(by_provider.values()))))
    lines = canned_banner(meta, providers)
    lines += _header(meta) if meta else []
    core = core_section(by_provider, (meta or {}).get("core", []))
    lines += [*core, "### All cases", ""] if core else []
    lines += ["| case | " + " | ".join(providers) + " |", "|---|" + "---|" * len(providers)]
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
            bad = [f"{c.name}: {c.detail}" for c in r.checks if not c.passed and not c.skipped] + [
                f"judge: {j.criterion} - {j.reason}" for j in r.judged if not j.passed
            ]
            if r.expected_to_fail:
                bad.insert(0, f"negative control is {r.control_state}" + (f" ({r.undetermined_reason})" if r.undetermined_reason else ""))
            failures.append(f"- **{case_id}** [{p}] {len(failed)}/{len(runs)} runs failed, outcome={r.outcome}: " + ("; ".join(bad) or r.error or "unexpected outcome"))
    if failures:
        lines += ["", "### Failures", *failures]
    for p, rs in by_provider.items():
        skipped = [f"- {r.case_id} (run {r.run}) SKIPPED {c.name}: {c.detail}" for r in rs for c in r.checks if c.skipped]
        if skipped:
            lines += ["", f"### Skipped checks [{p}]", "A skipped check looked at an artifact that was not produced; it counts as neither a pass nor a failure.", *skipped]
    for p, rs in by_provider.items():
        lines += ["", f"### Categories [{p}]", *category_table(rs), "", f"### Cases [{p}]", *case_table(rs)]
    for p, g in (gates or {}).items():
        lines += ["", f"### Quality gate [{p}]: {'PASSED' if g.passed else 'FAILED'}"]
        lines += [f"- reason: {r}" for r in g.reasons] + [f"- note: {w}" for w in g.warnings]
        lines += [f"- {k}: {v}" for k, v in g.numbers.items()]
    return "\n".join(lines) + "\n"


def save(by_provider: dict[str, list[CaseResult]], out_dir: str | Path, meta: dict | None = None, gates: dict | None = None) -> Path:
    """Write `<utc stamp>.json` (full data) and `<utc stamp>.md` (summary) into `out_dir`; return the Markdown path."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    core = (meta or {}).get("core", [])
    payload = {p: {"metrics": metrics(rs), "results": [r.to_dict() for r in rs]} for p, rs in by_provider.items()}
    if core_section(by_provider, core):
        for p, rs in by_provider.items():
            payload[p]["core_metrics"] = metrics([r for r in rs if r.case_id in core])
    for p, g in (gates or {}).items():
        payload[p]["gate"] = g.to_dict()
    if meta:
        payload["_meta"] = meta
    (out / f"{stamp}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = out / f"{stamp}.md"
    summary.write_text(markdown(by_provider, meta, gates), encoding="utf-8")
    return summary
