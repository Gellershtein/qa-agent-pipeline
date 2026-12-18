from __future__ import annotations

from pathlib import Path

from .connectors import JiraTracker, QaseManagement

TARGETS = ("jira", "qase")


def publish_run(run_dir: str | Path, targets: tuple[str, ...], apply: bool = False) -> dict[str, list[str]]:
    """Publish a finished run's tasks.md / test-model.md. Without `apply` it is a dry run: nothing is sent."""
    run = Path(run_dir)
    out: dict[str, list[str]] = {}
    if "jira" in targets:
        out["jira"] = JiraTracker.from_env(dry_run=not apply).create_tasks((run / "tasks.md").read_text("utf-8"))
    if "qase" in targets:
        out["qase"] = QaseManagement.from_env(dry_run=not apply).publish((run / "test-model.md").read_text("utf-8"))
    return out
