"""Task tracker: creates Jira Cloud issues from the planner's Markdown task list.

Owns: payload building (ADF description, labels), duplicate detection and issue creation.
With `dry_run` (the default) it builds payloads only and never calls Jira. Never edits anything;
deletes only on `qa-agent-pipeline cleanup --apply`, by key and only what carries the `qa-agent-pipeline` mark.
Called by the pipeline's publish step through the `TaskTracker` interface.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable, Collection

from .base import TaskTracker
from .errors import ApiError, NotFound, PartialFailure
from .http import JsonClient, Transport, basic_auth, env, require_https, require_project, urllib_transport
from .parse import TaskItem, parse_tasks

# Label put on every created issue; also the key for finding earlier issues.
LABEL = "qa-agent-pipeline"
# Jira summary limit (characters).
MAX_SUMMARY = 250
# Safe cap for the description text, below the Jira field limit.
MAX_DESCRIPTION = 32000


def label(text: str) -> str:
    """Jira labels cannot contain spaces."""
    return re.sub(r"\s+", "_", text.strip())


def summary_of(title: str) -> str:
    """Normalize a task title into a Jira summary: one line, collapsed spaces, at most `MAX_SUMMARY` chars."""
    return re.sub(r"\s+", " ", title).strip()[:MAX_SUMMARY]


def _jql_quote(text: str) -> str:
    """Quote a value for JQL, escaping backslashes and double quotes."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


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
    """Create Jira Cloud issues from the planner's task list. `dry_run` only builds the payloads.

    Creation is idempotent: before each POST the tracker searches for an issue with the same label and
    summary, so a re-run does not duplicate issues. `payloads` keeps every payload built, for inspection.
    """

    def __init__(
        self,
        base_url: str,
        email: str,
        token: str,
        project_key: str,
        issue_type: str | None = None,
        dry_run: bool = True,
        transport: Transport = urllib_transport,
    ) -> None:
        self.project_key, self.dry_run = project_key, dry_run
        self.issue_type = issue_type or os.environ.get("JIRA_ISSUE_TYPE", "").strip() or "Task"
        self.client = JsonClient(require_https(base_url, "JIRA_BASE_URL"), {"Authorization": basic_auth(email, token)}, transport)
        self.payloads: list[dict] = []

    @classmethod
    def from_env(cls, dry_run: bool = True, transport: Transport = urllib_transport) -> "JiraTracker":
        """Build a tracker from `JIRA_*` environment variables."""
        return cls(
            env("JIRA_BASE_URL", "JIRA_URL"), env("JIRA_EMAIL"), env("JIRA_API_TOKEN"), env("JIRA_PROJECT"),
            dry_run=dry_run, transport=transport,
        )

    def payload_for(self, task: TaskItem) -> dict:
        """Build the Jira create-issue body for one task (project, type, summary, ADF description, labels)."""
        body = task.description or task.title
        if task.requirement_ids:
            body += f"\n\nRelated requirements: {', '.join(task.requirement_ids)}"
        return {
            "fields": {
                "project": {"key": self.project_key},
                "issuetype": {"name": self.issue_type},
                "summary": summary_of(task.title),
                "description": adf(body[:MAX_DESCRIPTION]),
                "labels": list(dict.fromkeys(label(x) for x in [LABEL, *task.requirement_ids])),
            }
        }

    def find_existing(self, task: TaskItem, taken: Collection[str] = ()) -> str | None:
        """Key of an issue already created for this task (read-only JQL search by label and summary).

        `taken` are the issues of earlier tasks of the same list: two tasks may have the same title."""
        clauses = [f"project = {_jql_quote(self.project_key)}", f"labels = {_jql_quote(LABEL)}"]
        if task.requirement_ids:
            clauses.append(f"labels = {_jql_quote(label(task.requirement_ids[0]))}")
        wanted = summary_of(task.title)
        token = None
        while True:
            params = {"jql": " AND ".join(clauses), "fields": "summary", "maxResults": 100}
            if token:
                params["nextPageToken"] = token
            data = self.client.request("GET", "/rest/api/3/search/jql", params=params)
            issues = data.get("issues")
            if not isinstance(issues, list):  # not proof that nothing exists, so nothing may be created
                raise ApiError("Jira answered a search without a list of issues")
            for issue in issues:
                if issue["key"] not in taken and summary_of(issue.get("fields", {}).get("summary", "")) == wanted:
                    return issue["key"]
            token = data.get("nextPageToken")
            if not token or data.get("isLast", False):
                return None

    def create_tasks(self, tasks_markdown: str) -> list[str]:
        """Create one issue per task and return a status string or key for each.

        Entries look like `(dry-run) title`, `(exists) KEY` or a new KEY. On the first API failure it stops and
        raises `PartialFailure` carrying the keys already created, so the caller can report and resume.
        """
        keys: list[str] = []
        created: list[str] = []
        existing: list[str] = []
        for task in parse_tasks(tasks_markdown):
            payload = self.payload_for(task)
            self.payloads.append(payload)
            if self.dry_run:
                keys.append(f"(dry-run) {task.title}")
                continue
            try:
                found = self.find_existing(task, [*created, *existing])
                if found:
                    keys.append(f"(exists) {found}")
                    existing.append(found)
                    continue
                key = self.client.request("POST", "/rest/api/3/issue", body=payload).get("key")
                if not isinstance(key, str) or not key.strip():
                    raise ApiError("Jira answered without an issue key")
            except (ApiError, KeyError, TypeError, ValueError, AttributeError) as exc:
                cause = exc if isinstance(exc, ApiError) else ApiError(f"Jira answered in an unexpected shape ({type(exc).__name__})")
                raise PartialFailure(
                    f"Jira stopped at task {len(keys) + 1} ({task.title!r}): {cause}. Already created: {', '.join(created) or 'nothing'}",
                    created,
                    task.title,
                    cause,
                    existing,
                ) from exc
            created.append(key)
            if self.on_created:
                self.on_created(key)
            keys.append(key)
        return keys

    def delete_issues(self, keys: list[str], on_deleted: Callable[[str], None]) -> None:
        """Delete issues one by one and call `on_deleted` after each. An issue that is already gone counts as deleted.

        An issue without the `qa-agent-pipeline` label, or one that now has another key, stops the cleanup: it is not ours to delete.
        Jira answers 404 also without access, so the project itself is asked for first."""
        if keys and not self.dry_run:
            require_project(self.client, f"/rest/api/3/project/{self.project_key}", f"Jira project {self.project_key}")
        for key in [] if self.dry_run else keys:
            try:
                issue = self.client.request("GET", f"/rest/api/3/issue/{key}", params={"fields": "labels"})
                if issue.get("key") != key or LABEL not in (issue.get("fields") or {}).get("labels", []):
                    raise ApiError(f"Jira: {key} no longer looks like an issue created by {LABEL}; it was not deleted")
                self.client.request("DELETE", f"/rest/api/3/issue/{key}")
            except NotFound:
                pass
            on_deleted(key)
