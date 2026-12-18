from __future__ import annotations

from pathlib import Path

from .connectors import JiraMcpTracker, JiraTracker, QaseManagement, QaseMcpManagement

TARGETS = ("jira", "qase")
MODES = ("mcp", "rest")


def publish_run(
    run_dir: str | Path,
    targets: tuple[str, ...],
    apply: bool = False,
    jira_mode: str = "mcp",
    qase_mode: str = "mcp",
) -> dict[str, list[str]]:
    """Publish a finished run's tasks.md / test-model.md. Without `apply` it is a dry run: nothing is sent.

    By default Jira and Qase are written by an agent that has the matching MCP tools; `rest` calls the APIs directly.
    """
    run = Path(run_dir)
    out: dict[str, list[str]] = {}
    if "jira" in targets:
        jira = JiraMcpTracker if jira_mode == "mcp" else JiraTracker
        out["jira"] = jira.from_env(dry_run=not apply).create_tasks((run / "tasks.md").read_text("utf-8"))
    if "qase" in targets:
        qase = QaseMcpManagement if qase_mode == "mcp" else QaseManagement
        out["qase"] = qase.from_env(dry_run=not apply).publish((run / "test-model.md").read_text("utf-8"))
    return out
