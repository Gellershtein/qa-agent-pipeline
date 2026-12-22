from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .agents import AGENTS, AgentSpec
from .autotests import write_files
from .gates import HumanEscalation, check_gate, needs_human
from .pii import PiiReport, mask_pii
from .providers import LLMProvider

MAX_ATTEMPTS = 2


@dataclass
class RunResult:
    run_dir: Path
    artifacts: dict[str, Path] = field(default_factory=dict)
    pii: PiiReport = field(default_factory=PiiReport)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_agent(provider: LLMProvider, spec: AgentSpec, context: str) -> str:
    prompt = context
    for attempt in range(1, MAX_ATTEMPTS + 1):
        output = provider.complete(spec.system_prompt(), prompt).text
        gate = check_gate(spec, output)
        if gate.passed:
            return output
        prompt = (
            f"{context}\n\nYour previous answer failed the quality gate: "
            f"{'; '.join(gate.issues)}. Return the full answer again with every required section."
        )
    raise HumanEscalation(spec.id, f"quality gate failed after {MAX_ATTEMPTS} attempts: {'; '.join(gate.issues)}")


def run_pipeline(
    requirements: str,
    provider: LLMProvider,
    out_dir: str | Path = "runs",
    mask: bool = True,
    stop_after: str | None = None,
) -> RunResult:
    """requirements -> review -> ... -> report. Each step passes a gate first.

    With `mask` (default) personal data and secrets are replaced before any model sees the text and before it is saved.
    `stop_after` ends the run successfully after the agent with that id (handy for cheap, focused evals)."""
    if stop_after is not None and stop_after not in {a.id for a in AGENTS}:
        raise ValueError(f"unknown agent {stop_after!r}; choose from {', '.join(a.id for a in AGENTS)}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = Path(out_dir) / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    result = RunResult(run_dir)
    if mask:
        requirements, result.pii = mask_pii(requirements)
        (run_dir / "pii-report.json").write_text(json.dumps(result.pii.counts, indent=2), encoding="utf-8")
    (run_dir / "requirements.md").write_text(requirements, encoding="utf-8")

    context = f"# Requirements\n\n{requirements}"
    for spec in AGENTS:
        try:
            output = _run_agent(provider, spec, context)
        except HumanEscalation as exc:
            _write_meta(run_dir, provider, status="escalated", reason=f"[{exc.step}] {exc.reason}")
            raise
        path = run_dir / spec.artifact
        path.write_text(output + "\n", encoding="utf-8")
        result.artifacts[spec.id] = path
        if spec.id == "autotests":
            write_files(output, run_dir)  # static checks already passed in the gate; nothing is executed
        reason = needs_human(spec, output)
        if reason:
            _write_meta(run_dir, provider, status="escalated", reason=reason)
            raise HumanEscalation(spec.id, reason)
        context += f"\n\n# {spec.role} output ({spec.id})\n\n{output}"
        if spec.id == stop_after:
            break

    _write_meta(run_dir, provider, status="done", stopped_after=stop_after)
    return result


def _write_meta(
    run_dir: Path, provider: LLMProvider, *, status: str, reason: str = "", stopped_after: str | None = None
) -> None:
    """run.json is what `publish` trusts: the outcome of the run and the SHA-256 of every artifact it wrote."""
    names = ["requirements.md", *(spec.artifact for spec in AGENTS)]
    hashes = {name: file_sha256(run_dir / name) for name in names if (run_dir / name).is_file()}
    meta = {"status": status, "reason": reason, "provider": provider.name, "artifact_hashes": hashes}
    if stopped_after:
        meta["stopped_after"] = stopped_after
    (run_dir / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
