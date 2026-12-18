from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .runner import CaseResult


def metrics(results: list[CaseResult]) -> dict:
    total = len(results) or 1
    checks = [c for r in results for c in r.checks]
    judged = [j for r in results for j in r.judged if not j.error]
    return {
        "cases": len(results),
        "case_pass_rate": round(sum(r.passed for r in results) / total, 3),
        "outcome_match_rate": round(sum(r.outcome_ok for r in results) / total, 3),
        "check_pass_rate": round(sum(c.passed for c in checks) / (len(checks) or 1), 3),
        "judge_pass_rate": round(sum(j.passed for j in judged) / (len(judged) or 1), 3) if judged else None,
        "gate_failures": sum(r.outcome == "gate_failed" for r in results),
        "errors": sum(r.outcome == "error" or any(j.error for j in r.judged) for r in results),
    }


def markdown(by_provider: dict[str, list[CaseResult]]) -> str:
    providers = list(by_provider)
    ids = [r.case_id for r in next(iter(by_provider.values()))]
    lines = ["| case | " + " | ".join(providers) + " |", "|---|" + "---|" * len(providers)]
    for case_id in ids:
        row = []
        for p in providers:
            r = next(x for x in by_provider[p] if x.case_id == case_id)
            row.append("PASS" if r.passed else f"FAIL ({r.outcome})")
        lines.append(f"| {case_id} | " + " | ".join(row) + " |")
    lines += ["", "| metric | " + " | ".join(providers) + " |", "|---|" + "---|" * len(providers)]
    keys = list(metrics(next(iter(by_provider.values()))))
    for key in keys:
        lines.append(f"| {key} | " + " | ".join(str(metrics(by_provider[p])[key]) for p in providers) + " |")
    failures = [(p, r) for p, rs in by_provider.items() for r in rs if not r.passed]
    if failures:
        lines += ["", "### Failures"]
        for p, r in failures:
            bad = [f"{c.name}: {c.detail}" for c in r.checks if not c.passed] + [
                f"judge: {j.criterion} - {j.reason}" for j in r.judged if not j.passed
            ]
            lines.append(f"- **{r.case_id}** [{p}] outcome={r.outcome}: " + ("; ".join(bad) or r.error or "unexpected outcome"))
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
