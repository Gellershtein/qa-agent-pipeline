"""Publishing a finished run to Jira (tasks) and Qase (test cases).

Role: the only place where the flow writes to external systems, and only after `check_publishable` proves the run
finished, was not blocked by its review and its files are the ones the run hashed. Defaults to a dry run. Keeps a
receipt in `published.json` to avoid duplicates. Called by `cli` (`publish` and `run --publish`).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .agents import AGENTS
from .connectors import ConfigError, JiraMcpTracker, JiraTracker, QaseManagement, QaseMcpManagement
from .connectors.errors import NothingCreated, PartialFailure
from .gates import needs_human

# publish targets, in the order they are written (Jira first)
TARGETS = ("jira", "qase")
# mcp: an agent with the service's MCP tools; rest: direct API calls
MODES = ("mcp", "rest")
# the review spec is reused to re-check that the review did not block the run
_REVIEW = next(spec for spec in AGENTS if spec.id == "review")


class PublishBlocked(ConfigError):
    """A run may not be published: it is unfinished, blocked by its review, or its files changed after the run."""


def check_publishable(run: Path, files: tuple[str, ...], running: bool = False) -> dict[str, str]:
    """Refuse to publish unless the run finished cleanly and the files are the ones it produced.

    Checked in code, not in a prompt: a run that stopped for a person (or never finished) must not reach Jira or
    Qase even when its task and test files are lying on disk. Returns the text of each file, read once: the text
    that was hashed is the text that gets published. `running` also accepts a run that is still under way: its finished
    steps passed their gates, and the review and the hashes are checked in the same way."""
    meta_path = run / "run.json"
    if not meta_path.is_file():
        raise PublishBlocked(f"{run} has no run.json: only a finished `qa-agent-pipeline run` can be published")
    try:
        meta = json.loads(meta_path.read_text("utf-8"))
    except ValueError as exc:
        raise PublishBlocked(f"{meta_path} is not valid JSON: {exc}") from exc
    if meta.get("status") not in (("done", "running") if running else ("done",)):
        reason = f": {meta['reason']}" if meta.get("reason") else ""
        raise PublishBlocked(f"the run is {meta.get('status', 'unfinished')!s}, not done{reason}")
    review = run / _REVIEW.artifact
    if not review.is_file():
        raise PublishBlocked(f"{_REVIEW.artifact} is missing: a finished run always has its review")
    blocked = needs_human(_REVIEW, review.read_text("utf-8"))
    if blocked:
        raise PublishBlocked(f"the review blocks publishing ({blocked})")
    hashes = meta.get("artifact_hashes", {})
    texts = {}
    for name in files:
        path = run / name
        if not path.is_file():
            raise PublishBlocked(f"{name} was not produced by this run (it stopped before that step?)")
        data = path.read_bytes()
        if hashes.get(name) != hashlib.sha256(data).hexdigest():
            raise PublishBlocked(f"{name} differs from what the run produced; re-run instead of editing by hand")
        texts[name] = data.decode("utf-8")
    return texts


def _journal(run: Path) -> dict:
    """Contents of the run's `published.json`, or an empty dict when nothing was published yet."""
    path = run / "published.json"
    return json.loads(path.read_text("utf-8")) if path.is_file() else {}


def _record(
    run: Path, target: str, items: list[str], complete: bool, mode: str, existing: list[str] | None = None,
    suite: str = "",
) -> None:
    """published.json is the run's receipt: what each target created, when, and whether it finished.

    An earlier entry of the same target is kept under `history` (oldest first), never overwritten."""
    journal = _journal(run)
    entry: dict = {
        "items": items, "complete": complete, "mode": mode, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if existing:
        entry["existing"] = existing
    if suite:
        entry["suite"] = suite  # the Qase suite of the run, which `evidence` opens to show all the cases
    previous = journal.get(target)
    if isinstance(previous, dict):
        entry["history"] = [*previous.get("history", []), {k: v for k, v in previous.items() if k != "history"}]
    journal[target] = entry
    (run / "published.json").write_text(json.dumps(journal, indent=2, ensure_ascii=False), encoding="utf-8")


def _restore(run: Path, target: str, before: dict | None) -> None:
    """Put the entry of a target back to what it was before the write in progress was noted."""
    journal = _journal(run)
    journal.pop(target, None)
    if before is not None:
        journal[target] = before
    if journal:
        (run / "published.json").write_text(json.dumps(journal, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        (run / "published.json").unlink(missing_ok=True)


def publish_run(
    run_dir: str | Path,
    targets: tuple[str, ...],
    apply: bool = False,
    jira_mode: str = "mcp",
    qase_mode: str = "mcp",
    again: bool = False,
    running: bool = False,
) -> dict[str, list[str]]:
    """Publish a finished run's tasks.md / test-model.md. Without `apply` it is a dry run: nothing is sent.

    Jira goes first, then Qase. By default both are written by an agent that has the matching MCP tools; `rest` calls
    the APIs directly. The Qase cases go into a suite named after the run. A run that did not finish, whose review is
    blocking, or whose files were changed is refused (dry run too). Every target's settings are checked before the first
    write. With `apply` the result of every target is written to `published.json` (earlier entries are kept in `history`);
    a target that already finished is refused unless `again` is set, and so is an unfinished MCP target, because an agent
    cannot tell what it already created. `running` is for a front end that publishes the finished steps of a run which is
    still under way; the command line never sets it.
    """
    run = Path(run_dir)
    files = tuple(name for target, name in (("jira", "tasks.md"), ("qase", "test-model.md")) if target in targets)
    texts = check_publishable(run, files, running)
    done = _journal(run)
    if apply and not again:
        finished = [t for t in targets if done.get(t, {}).get("complete")]
        if finished:
            raise PublishBlocked(
                f"{', '.join(finished)} already published from this run (see published.json); use --again to repeat it"
            )
        modes = {"jira": jira_mode, "qase": qase_mode}
        unfinished = [
            f"{t} (created: {', '.join(done[t].get('items') or []) or 'nothing'})"
            for t in targets
            if t in done and not done[t].get("complete") and "mcp" in (modes[t], done[t].get("mode"))
        ]
        if unfinished:
            raise PublishBlocked(
                f"{', '.join(unfinished)} stopped half-way through an agent (MCP) write, which cannot skip what already "
                "exists; check the remote project, then use --again to repeat it"
            )
    suites = {}
    plan = []  # every connector is built, and so every setting checked, before anything is written
    for target in (t for t in TARGETS if t in targets):  # Jira before Qase
        if target == "jira":
            mode, tracker = jira_mode, (JiraMcpTracker if jira_mode == "mcp" else JiraTracker).from_env(dry_run=not apply)
            plan.append((target, mode, lambda tracker=tracker: tracker.create_tasks(texts["tasks.md"])))
        else:
            mode, qase = qase_mode, (QaseMcpManagement if qase_mode == "mcp" else QaseManagement).from_env(dry_run=not apply)
            if not qase.suite_title:
                qase.suite_title = f"qa-agent-pipeline {run.name}"
            suites[target] = qase.suite_title
            plan.append((target, mode, lambda qase=qase: qase.publish(texts["test-model.md"])))
    out: dict[str, list[str]] = {}
    for target, mode, action in plan:
        # An agent can be cut off at any moment, so its write is on the receipt before it starts, and a repeat needs `again`.
        started = apply and mode == "mcp"
        before = _journal(run).get(target)
        if started:
            _record(run, target, [], False, mode, suite=suites.get(target, ""))
        try:
            out[target] = action()
        except PartialFailure as exc:
            if apply:
                _restore(run, target, before)
                _record(run, target, exc.created, False, mode, exc.existing, suites.get(target, ""))
            raise
        except (NothingCreated, ConfigError):
            if started:
                _restore(run, target, before)
            raise
        if started:
            _restore(run, target, before)
        if apply:
            _record(run, target, out[target], True, mode, suite=suites.get(target, ""))
    return out
