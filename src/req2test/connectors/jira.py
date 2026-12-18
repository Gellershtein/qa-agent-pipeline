from __future__ import annotations

from .base import TaskTracker
from .http import JsonClient, Transport, basic_auth, env, urllib_transport
from .parse import TaskItem, parse_tasks

LABEL = "req2test"


def adf(text: str) -> dict:
    """Atlassian Document Format with one paragraph per line (Jira Cloud API v3 needs ADF)."""
    paragraphs = [p for p in text.split("\n") if p.strip()] or [""]
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": p}] if p else []} for p in paragraphs
        ],
    }


class JiraTracker(TaskTracker):
    """Create Jira Cloud issues from the planner's task list. `dry_run` only builds the payloads."""

    def __init__(
        self,
        base_url: str,
        email: str,
        token: str,
        project_key: str,
        issue_type: str = "Task",
        dry_run: bool = True,
        transport: Transport = urllib_transport,
    ) -> None:
        self.project_key, self.issue_type, self.dry_run = project_key, issue_type, dry_run
        self.client = JsonClient(base_url, {"Authorization": basic_auth(email, token)}, transport)
        self.payloads: list[dict] = []

    @classmethod
    def from_env(cls, dry_run: bool = True, transport: Transport = urllib_transport) -> "JiraTracker":
        return cls(
            env("JIRA_BASE_URL", "JIRA_URL"), env("JIRA_EMAIL"), env("JIRA_API_TOKEN"), env("JIRA_PROJECT"),
            dry_run=dry_run, transport=transport,
        )

    def payload_for(self, task: TaskItem) -> dict:
        body = task.description or task.title
        if task.requirement_ids:
            body += f"\n\nRelated requirements: {', '.join(task.requirement_ids)}"
        return {
            "fields": {
                "project": {"key": self.project_key},
                "issuetype": {"name": self.issue_type},
                "summary": task.title,
                "description": adf(body),
                "labels": [LABEL, *task.requirement_ids],
            }
        }

    def create_tasks(self, tasks_markdown: str) -> list[str]:
        keys = []
        for task in parse_tasks(tasks_markdown):
            payload = self.payload_for(task)
            self.payloads.append(payload)
            if self.dry_run:
                keys.append(f"(dry-run) {task.title}")
                continue
            keys.append(self.client.request("POST", "/rest/api/3/issue", body=payload)["key"])
        return keys
