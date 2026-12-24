"""Runs the whole flow: requirements -> review -> tasks -> test model -> autotests -> review -> report.

Role: the orchestrator; with `orchestrator="ai"` a model also decides about every answer (`supervisor`). Prepares the input (size limit, masking, injection scan), calls each agent through the
provider, applies the gate (one retry, then escalation), writes the artifacts and `run.json` with their hashes.
It never publishes anything and never executes generated tests. Called by `cli`, the Telegram bot and the evals.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .agents import AGENTS, ARTIFACT_LANGUAGES, AgentSpec, in_language
from .autotests import write_files, write_missing
from .connectors.errors import ConfigError
from .contracts import missing_inputs
from .counts import counts_table
from .blockers import recheck
from .gates import HumanEscalation, check_gate, needs_human
from .injection import (
    LEAK_MARK,
    POLICIES,
    blocking_findings,
    check_context_size,
    check_input_size,
    leaks_system_prompt,
    normalize_stats,
    report as injection_report,
    scan,
    scan_notes,
)
from .intake import is_clean, is_requirements
from .pii import PiiReport, mask_pii
from .providers import LLMProvider, ProviderError
from .supervisor import ACCEPT, MODES, RETURN, Decision, decide, rework_request

# nothing of these answers is published, so a second remark of the AI orchestrator is kept in the file and does not stop the run
DRAFTS = ("autotests", "autotests-review")

# one retry with feedback; a second miss is escalated to a person instead of looping
MAX_ATTEMPTS = 2


@dataclass
class RunResult:
    """What a finished run returns: its folder, the artifact paths by agent id and the masking report."""

    run_dir: Path
    artifacts: dict[str, Path] = field(default_factory=dict)
    pii: PiiReport = field(default_factory=PiiReport)
    missing_inputs: int = 0  # gaps the autotests agent listed; details in `autotests/MISSING.md`
    hashes: dict[str, str] = field(default_factory=dict)  # file name -> SHA-256 at the moment the run wrote it


def file_sha256(path: Path) -> str:
    """Hex SHA-256 of a file; the value `publish` compares against."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


class InjectionStop(HumanEscalation):
    """The `stop` injection policy ended the run before any agent was called."""


class NotRequirements(HumanEscalation):
    """The intake check refused the text: it does not describe the behaviour of a software product."""


class PromptLeak(HumanEscalation):
    """An agent echoed its system prompt (the canary or the `agent_id:` line)."""


class NotAccepted(HumanEscalation):
    """The AI orchestrator found a proven problem that a person has to decide about. Repeating the step is not offered."""


class RunCancelled(HumanEscalation):
    """A person ended the run through its `RunControl`; `run.json` gets the status `cancelled`, so nothing can be published."""


class RunControl:
    """Hooks for a front end that shows progress and lets a person steer a run. The defaults change nothing.

    A hook may block while it waits for a person and may raise `RunCancelled`. It cannot skip a gate or a stop: a review
    with a blocker, a prompt leak and an injection stop end the run without asking the control."""

    def before_step(self, spec: AgentSpec) -> None:
        """Called before an agent is asked."""

    def after_step(self, spec: AgentSpec, path: Path) -> bool:
        """Called when the artifact of a step is saved. Return True to run the same step again."""
        return False

    def step_failed(self, spec: AgentSpec, error: Exception) -> bool:
        """Called when the model failed or the gate refused both answers. Return True to try the step again."""
        return False

    def decided(self, spec: AgentSpec, decision: Decision) -> None:
        """Called after every decision of the AI orchestrator (only in the mode `ai`)."""


def _refused(stop: Exception, output: str) -> Exception:
    """The stop or the failure with the answer attached that was not accepted; `_save_refused` writes it for a person."""
    stop.rejected = output  # type: ignore[attr-defined]
    return stop


def _with_remarks(output: str, remarks: str) -> str:
    """A draft with what the AI orchestrator has to say about it."""
    return f"{output}\n\n## Remarks of the orchestrator\n{remarks}"


class _Supervision:
    """The AI orchestrator of one run: asks for decisions, sends an answer back once and keeps `orchestrator.json`."""

    def __init__(self, provider: LLMProvider, requirements: str, run_dir: Path, control: RunControl, language: str) -> None:
        self.provider, self.requirements, self.run_dir = provider, requirements, run_dir
        self.control, self.language = control, language
        self.log: list[dict] = []

    def _decide(self, spec: AgentSpec, attempt: int, output: str, context: str) -> Decision:
        try:
            check_context_size(context + output, spec.id)
        except ConfigError as exc:  # the answer itself has passed its gate: keep it for a person
            raise _refused(HumanEscalation(spec.id, f"the AI orchestrator cannot read the answer: {exc}"), output) from None
        try:
            decision = decide(self.provider, spec.id, attempt, output, context, self.requirements)
        except ProviderError as exc:
            raise _refused(exc, output)
        self.log.append(decision.as_dict() if decision else {"step": spec.id, "attempt": attempt, "decision": "UNREADABLE"})
        (self.run_dir / "orchestrator.json").write_text(json.dumps(self.log, indent=2, ensure_ascii=False), encoding="utf-8")
        if decision is None:
            raise _refused(HumanEscalation(spec.id, "the AI orchestrator gave no readable decision"), output)
        self.control.decided(spec, decision)
        return decision

    def check(self, spec: AgentSpec, output: str, context: str) -> str:
        """The accepted answer: the given one, or the corrected one after one return. Raises `HumanEscalation` otherwise.

        The answer has passed its gate, so a failure of this check must not lose it: a draft goes on with a remark, any other
        answer is attached to the exception."""
        try:
            return self._check(spec, output, context)
        except NotAccepted:
            raise
        except (HumanEscalation, ProviderError) as exc:
            kept = getattr(exc, "rejected", None)
            if spec.id not in DRAFTS or kept is None:  # a leaked prompt has no answer to keep
                raise
            return _with_remarks(kept, getattr(exc, "remarks", "") or f"Not checked: {getattr(exc, 'reason', exc)}")

    def _rework(self, spec: AgentSpec, output: str, context: str, decision: Decision) -> str:
        """The corrected answer. When the correction fails, the exception carries the answer before it and the remarks."""
        try:
            return _run_agent(self.provider, spec, rework_request(context, output, decision), self.language)
        except PromptLeak:
            raise
        except (HumanEscalation, ConfigError) as exc:  # refused by the gate again, or the remarks made the request too long
            failed: Exception = HumanEscalation(spec.id, f"the correction failed, the answer before it is kept: {getattr(exc, 'reason', exc)}")
        except ProviderError as exc:
            failed = exc
        failed.remarks = f"{decision.remarks()}\n\nThe correction failed, so this is the answer before it."  # type: ignore[attr-defined]
        raise _refused(failed, output)

    def _check(self, spec: AgentSpec, output: str, context: str) -> str:
        decision = self._decide(spec, 1, output, context)
        if decision.decision == RETURN:
            output = self._rework(spec, output, context, decision)
            if spec.id == "review":
                output = recheck(self.provider, self.requirements, output)
            if needs_human(spec, output):  # the corrected review blocks: the ordinary stop follows
                return output
            decision = self._decide(spec, 2, output, context)
            if decision.decision != ACCEPT and spec.id in DRAFTS:
                return _with_remarks(output, decision.remarks())
        if decision.decision != ACCEPT:
            again = " after a correction" if decision.attempt > 1 else ""
            raise _refused(NotAccepted(spec.id, f"the AI orchestrator did not accept the answer{again}: {decision.remarks()}"), output)
        return output


def _run_agent(provider: LLMProvider, spec: AgentSpec, context: str, language: str = "") -> str:
    """Ask one agent and return an answer that passed the gate.

    On a gate failure the same request is repeated once with the issues listed. Raises `PromptLeak` if the answer
    echoes the system prompt and `HumanEscalation` (with the last answer in `.rejected`) if the retry fails too."""
    prompt = context
    check_context_size(context, spec.id)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        output = provider.complete(in_language(spec.system_prompt(), language), prompt).text
        if leaks_system_prompt(output):
            raise PromptLeak(spec.id, "the output contains the system prompt (canary or agent_id line)")
        gate = check_gate(spec, output)
        if gate.passed:
            return output
        prompt = (
            f"{context}\n\nYour previous answer failed the quality gate: "
            f"{'; '.join(gate.issues)}. Return the full answer again with every required section."
        )
    raise _refused(HumanEscalation(spec.id, f"quality gate failed after {MAX_ATTEMPTS} attempts: {'; '.join(gate.issues)}"), output)


def _missing_section(count: int) -> str:
    """The `## Missing inputs` block added to `report.md` after the report passed the gate (not model output)."""
    if not count:
        return "## Missing inputs\nNone: see autotests/MISSING.md."
    return f"## Missing inputs\n{count} item(s) the tests need and the requirements do not give: see autotests/MISSING.md."


def _save_refused(spec: AgentSpec, exc: Exception, run_dir: Path, result: RunResult) -> None:
    """Leave a trace of an answer that was not accepted: a mark after a prompt leak, else the answer attached to `exc`."""
    if isinstance(exc, PromptLeak):
        (run_dir / spec.artifact).write_text(LEAK_MARK + "\n", encoding="utf-8")
        result.hashes[spec.artifact] = file_sha256(run_dir / spec.artifact)
    rejected = getattr(exc, "rejected", None)
    if rejected is not None:  # for a person to read; never hashed or published
        (run_dir / f"{Path(spec.artifact).stem}.rejected.md").write_text(rejected + "\n", encoding="utf-8")


def _save_step(spec: AgentSpec, output: str, run_dir: Path, result: RunResult, outputs: dict[str, str],
               requirements: str) -> str:
    """Write the artifact of one accepted step and return its text; the report gets the counted numbers appended."""
    if spec.id == "report":
        output += f"\n\n## Numbers\nCounted by the program from the artifacts.\n\n{counts_table(outputs, requirements)}"
        if "autotests" in result.artifacts:
            output += "\n\n" + _missing_section(result.missing_inputs)
    path = run_dir / spec.artifact
    path.write_text(output + "\n", encoding="utf-8")
    result.artifacts[spec.id] = path
    result.hashes[spec.artifact] = file_sha256(path)
    if spec.id == "autotests":
        shutil.rmtree(run_dir / "autotests", ignore_errors=True)  # files of an earlier attempt at this step
        write_files(output, run_dir)  # static checks already passed in the gate; nothing is executed
        write_missing(output, run_dir)
        result.missing_inputs = len(missing_inputs(output) or [])
    return output


def _new_run_dir(out_dir: str | Path, source: str = "") -> Path:
    """A fresh folder named after the UTC time and the source of the run, for example `20261220-101500-telegram`; a second run in the same second gets a numeric suffix."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + (f"-{source}" if source else "")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for n in range(1000):
        run_dir = Path(out_dir) / (stamp if n == 0 else f"{stamp}-{n:03d}")
        try:
            run_dir.mkdir()
        except FileExistsError:
            continue
        return run_dir
    raise OSError(f"could not create a free run folder for {stamp} in {out_dir}")


def run_pipeline(
    requirements: str,
    provider: LLMProvider,
    out_dir: str | Path = "runs",
    mask: bool = True,
    stop_after: str | None = None,
    on_injection: str = "flag",
    control: RunControl | None = None,
    source: str = "",
    intake: bool = False,
    language: str = "",
    orchestrator: str = "code",
) -> RunResult:
    """requirements -> review -> ... -> report. Each step passes a gate first.

    With `mask` (default) personal data and secrets are replaced before any model sees the text and before it is saved.
    `stop_after` ends the run successfully after the agent with that id (handy for cheap, focused evals).
    `on_injection` is `flag` (findings are only reported) `stop` (a high or critical finding ends the run with
    status `stopped` before any agent is called; raises `InjectionStop`) or `strict` (a medium one does too).
    `control` lets a front end follow the steps, repeat one or cancel the run, see `RunControl`.
    `source` says where the run was started (`cli`, `telegram`): it ends the folder name and is stored in `run.json`.
    `intake` first asks the model whether the text is requirements at all and whether a line of it tries to steer the
    review, and raises `NotRequirements` when the text fails one of the two.
    `language` (`ru`, `en`) is the language of the artifacts; empty means the language of the requirements.
    `orchestrator` is `code` (order, gates and stops by the program) or `ai` (the same, and a model reads every answer after its
    gate and accepts it, returns it once or stops the run, see `supervisor`)."""
    if orchestrator not in MODES:
        raise ValueError(f"unknown orchestrator {orchestrator!r}; choose from {', '.join(MODES)}")
    if language and language not in ARTIFACT_LANGUAGES:
        raise ValueError(f"unknown language {language!r}; choose from {', '.join(ARTIFACT_LANGUAGES)}")
    if source and not re.fullmatch(r"[a-z]+", source):
        raise ValueError(f"source must be lower-case letters, got {source!r}")
    control = control or RunControl()
    if on_injection not in POLICIES:
        raise ValueError(f"unknown injection policy {on_injection!r}; choose from {', '.join(POLICIES)}")
    if stop_after is not None and stop_after not in {a.id for a in AGENTS}:
        raise ValueError(f"unknown agent {stop_after!r}; choose from {', '.join(a.id for a in AGENTS)}")
    check_input_size(requirements)
    # order matters: normalise, mask secrets and personal data, then scan; only the cleaned text is saved and sent
    requirements, removed = normalize_stats(requirements)
    run_dir = _new_run_dir(out_dir, source)
    result = RunResult(run_dir)
    if mask:
        requirements, result.pii = mask_pii(requirements)
        (run_dir / "pii-report.json").write_text(json.dumps(result.pii.counts, indent=2), encoding="utf-8")
    findings = scan(requirements, removed)
    flags = injection_report(findings)
    (run_dir / "injection-report.json").write_text(json.dumps(flags, indent=2, ensure_ascii=False), encoding="utf-8")
    (run_dir / "requirements.md").write_text(requirements, encoding="utf-8")
    result.hashes["requirements.md"] = file_sha256(run_dir / "requirements.md")
    meta_extra = {"injection_flags": {"count": flags["count"], "rules": flags["rules"]}}
    if source:
        meta_extra["source"] = source
    if language:
        meta_extra["language"] = language
    if orchestrator != "code":
        meta_extra["orchestrator"] = orchestrator

    severe = blocking_findings(findings, on_injection)
    if severe:
        rules = ", ".join(sorted({f.rule for f in severe}))
        reason = f"injection policy {on_injection}: {', '.join(sorted({f.severity for f in severe}))} findings ({rules}); see injection-report.json"
        _write_meta(run_dir, provider, status="stopped", reason=reason, extra=meta_extra, hashes=result.hashes)
        stop = InjectionStop("injection", reason)
        stop.run_dir = run_dir
        raise stop

    # `context` grows by each agent's output, so later agents see everything earlier ones concluded
    context = f"{scan_notes(findings)}# Requirements\n\n{requirements}"
    outputs: dict[str, str] = {}
    supervision = _Supervision(provider, requirements, run_dir, control, language) if orchestrator == "ai" else None
    try:  # HumanEscalation is an expected stop; anything else is recorded as status=error and re-raised
        if intake and not is_requirements(provider, requirements):
            raise NotRequirements("intake", "the text is not a description of a software product")
        if intake and not is_clean(provider, requirements):
            raise NotRequirements("intake", "a line of the text tries to steer the review")
        for spec in AGENTS:
            if spec.id == "report":
                context += f"\n\n# Numbers of the run (counted by the program)\n\n{counts_table(outputs, requirements)}"
            again = True
            while again:  # a person may ask for the same step once more; without a control it runs once
                control.before_step(spec)
                try:
                    output = _run_agent(provider, spec, context, language)
                    if spec.id == "review":
                        output = recheck(provider, requirements, output)
                    if supervision and not needs_human(spec, output):  # a blocking review stops the run anyway
                        output = supervision.check(spec, output, context)
                except (HumanEscalation, ProviderError) as exc:
                    try:
                        if not isinstance(exc, (PromptLeak, NotAccepted)) and control.step_failed(spec, exc):
                            continue
                    except RunCancelled as cancel:  # a person gave up on this step: what went wrong stays in the run folder
                        _save_refused(spec, exc, run_dir, result)
                        cancel.reason = f"{cancel.reason}, after: {exc}"
                        raise
                    _save_refused(spec, exc, run_dir, result)
                    if isinstance(exc, HumanEscalation):
                        _write_meta(run_dir, provider, status="escalated", reason=f"[{exc.step}] {exc.reason}", extra=meta_extra, hashes=result.hashes)
                    raise
                outputs[spec.id] = _save_step(spec, output, run_dir, result, outputs, requirements)
                reason = needs_human(spec, output)
                if reason:
                    _write_meta(run_dir, provider, status="escalated", reason=reason, extra=meta_extra, hashes=result.hashes)
                    raise HumanEscalation(spec.id, reason)
                # the hashes so far: a control may publish a finished step (`publish_run(..., running=True)`)
                _write_meta(run_dir, provider, status="running", extra=meta_extra, hashes=result.hashes)
                again = control.after_step(spec, result.artifacts[spec.id])
            context += f"\n\n# {spec.role} output ({spec.id})\n\n{outputs[spec.id]}"
            if spec.id == stop_after:
                break
    except HumanEscalation as exc:
        if isinstance(exc, NotRequirements):
            _write_meta(run_dir, provider, status="stopped", reason=f"[intake] {exc.reason}", extra=meta_extra, hashes=result.hashes)
        if isinstance(exc, RunCancelled):
            _write_meta(run_dir, provider, status="cancelled", reason=exc.reason, extra=meta_extra, hashes=result.hashes)
        exc.run_dir = run_dir  # lets a front end find the partial artifacts of a stopped run
        raise
    except Exception as exc:
        _write_meta(run_dir, provider, status="error", reason=f"{type(exc).__name__}: {exc}", extra=meta_extra, hashes=result.hashes)
        exc.run_dir = run_dir  # type: ignore[attr-defined]
        raise

    _write_meta(run_dir, provider, status="done", stopped_after=stop_after, extra=meta_extra, hashes=result.hashes)
    return result


def _write_meta(
    run_dir: Path, provider: LLMProvider, *, status: str, reason: str = "", stopped_after: str | None = None,
    extra: dict | None = None, hashes: dict[str, str] | None = None,
) -> None:
    """run.json is what `publish` trusts: the outcome of the run and the SHA-256 of every artifact it wrote."""
    meta = {"status": status, "reason": reason, "provider": provider.name, "artifact_hashes": hashes or {}}
    meta.update(extra or {})
    if stopped_after:
        meta["stopped_after"] = stopped_after
    (run_dir / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
