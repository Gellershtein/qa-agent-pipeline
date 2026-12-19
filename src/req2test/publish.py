from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .agents import AGENTS
from .connectors import ConfigError, JiraMcpTracker, JiraTracker, QaseManagement, QaseMcpManagement
from .connectors.errors import PartialFailure
from .gates import needs_human
from .pipeline import file_sha256

TARGETS = ("jira", "qase")
MODES = ("mcp", "rest")
_REVIEW = next(spec for spec in AGENTS if spec.id == "review")


class PublishBlocked(ConfigError):
    """A run may not be published: it is unfinished, blocked by its review, or its files changed after the run."""


def check_publishable(run: Path, files: tuple[str, ...]) -> None:
    """Refuse to publish unless the run finished cleanly and the files are the ones it produced.

    Checked in code, not in a prompt: a run that stopped for a person (or never finished) must not reach Jira or
    Qase even when its task and test files are lying on disk."""
    meta_path = run / "run.json"
    if not meta_path.is_file():
        raise PublishBlocked(f"{run} has no run.json: only a finished `req2test run` can be published")
    try:
        meta = json.loads(meta_path.read_text("utf-8"))
    except ValueError as exc:
        raise PublishBlocked(f"{meta_path} is not valid JSON: {exc}") from exc
    if meta.get("status") != "done":
        reason = f": {meta['reason']}" if meta.get("reason") else ""
        raise PublishBlocked(f"the run is {meta.get('status', 'unfinished')!s}, not done{reason}")
    review = run / _REVIEW.artifact
    if review.is_file():
        blocked = needs_human(_REVIEW, review.read_text("utf-8"))
        if blocked:
            raise PublishBlocked(f"the review blocks publishing ({blocked})")
    hashes = meta.get("artifact_hashes", {})
    for name in files:
        path = run / name
        if not path.is_file():
            raise PublishBlocked(f"{name} was not produced by this run (it stopped before that step?)")
        if hashes.get(name) != file_sha256(path):
            raise PublishBlocked(f"{name} differs from what the run produced; re-run instead of editing by hand")


def _journal(run: Path) -> dict:
    path = run / "published.json"
    return json.loads(path.read_text("utf-8")) if path.is_file() else {}


def _record(run: Path, target: str, items: list[str], complete: bool, mode: str) -> None:
    """published.json is the run's receipt: what each target created, when, and whether it finished."""
    journal = _journal(run)
    journal[target] = {
        "items": items, "complete": complete, "mode": mode, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (run / "published.json").write_text(json.dumps(journal, indent=2, ensure_ascii=False), encoding="utf-8")


def publish_run(
    run_dir: str | Path,
    targets: tuple[str, ...],
    apply: bool = False,
    jira_mode: str = "mcp",
    qase_mode: str = "mcp",
    again: bool = False,
) -> dict[str, list[str]]:
    """Publish a finished run's tasks.md / test-model.md. Without `apply` it is a dry run: nothing is sent.

    Jira goes first, then Qase. By default both are written by an agent that has the matching MCP tools; `rest` calls
    the APIs directly (and puts the Qase cases in a suite named after the run). A run that did not finish, whose review is
    blocking, or whose files were changed is refused (dry run too). With `apply` the result of every target is written to
    `published.json`, and a target that already finished is refused unless `again` is set.
    """
    run = Path(run_dir)
    files = tuple(name for target, name in (("jira", "tasks.md"), ("qase", "test-model.md")) if target in targets)
    check_publishable(run, files)
    done = _journal(run)
    if apply and not again:
        finished = [t for t in targets if done.get(t, {}).get("complete")]
        if finished:
            raise PublishBlocked(
                f"{', '.join(finished)} already published from this run (see published.json); use --again to repeat it"
            )
    out: dict[str, list[str]] = {}
    for target in (t for t in TARGETS if t in targets):  # Jira before Qase
        if target == "jira":
            mode, tracker = jira_mode, (JiraMcpTracker if jira_mode == "mcp" else JiraTracker).from_env(dry_run=not apply)
            action = lambda: tracker.create_tasks((run / "tasks.md").read_text("utf-8"))  # noqa: E731
        else:
            mode, qase = qase_mode, (QaseMcpManagement if qase_mode == "mcp" else QaseManagement).from_env(dry_run=not apply)
            if isinstance(qase, QaseManagement) and not qase.suite_title:
                qase.suite_title = f"req2test {run.name}"
            action = lambda: qase.publish((run / "test-model.md").read_text("utf-8"))  # noqa: E731
        try:
            out[target] = action()
        except PartialFailure as exc:
            if apply:
                _record(run, target, exc.created, False, mode)
            raise
        if apply:
            _record(run, target, out[target], True, mode)
    return out
