"""Test management: creates Qase test cases from the designer's Markdown test model via the REST API.

Owns: payload building, suite lookup/creation, duplicate detection and case creation.
With `dry_run` (the default) it builds payloads only and never calls Qase. Never edits anything;
deletes only on `qa-agent-pipeline cleanup --apply`, by key and only what carries the `qa-agent-pipeline` mark.
Called by the pipeline's publish step through the `TestManagement` interface.
"""
from __future__ import annotations

import os
from collections.abc import Callable

from .base import TestManagement
from .errors import ApiError, NotFound, PartialFailure
from .http import JsonClient, Transport, env, require_https, require_project, urllib_transport
from .parse import TestCaseItem, parse_test_cases

# Tag put on every created case.
TAG = "qa-agent-pipeline"
# The numbers of the Qase system fields `priority` and `type`, as `GET /v1/system_field` lists them.
PRIORITIES = {"high": 1, "medium": 2, "low": 3}
TYPES = {"functional": 8, "security": 4, "usability": 5, "performance": 6}


class QaseManagement(TestManagement):
    """Create Qase test cases from the designer's test model. `dry_run` only builds the payloads.

    Cases go into one suite named `suite_title` (when set). Duplicate checks are scoped to that suite, so each
    run's suite holds its own copy while a re-run of the same suite does not duplicate cases.
    """

    def __init__(
        self,
        token: str,
        project_code: str,
        base_url: str = "https://api.qase.io",
        dry_run: bool = True,
        transport: Transport = urllib_transport,
        suite_title: str | None = None,
    ) -> None:
        self.project_code, self.dry_run, self.suite_title = project_code, dry_run, suite_title
        self.client = JsonClient(require_https(base_url, "the Qase base URL"), {"Token": token}, transport)
        self.payloads: list[dict] = []

    @classmethod
    def from_env(cls, dry_run: bool = True, transport: Transport = urllib_transport) -> "QaseManagement":
        """Build from `QASE_API_TOKEN`, `QASE_PROJECT` and optional `QASE_SUITE_TITLE`."""
        suite = os.environ.get("QASE_SUITE_TITLE", "").strip() or None
        return cls(env("QASE_API_TOKEN"), env("QASE_PROJECT"), dry_run=dry_run, transport=transport, suite_title=suite)

    @staticmethod
    def payload_for(case: TestCaseItem) -> dict:
        """Build the Qase create-case body: numbered steps, the expected result on the last step, priority, type
        and tags (the requirements, the test level and the design technique).

        A case without steps carries its expected result in the description instead.
        """
        steps = [{"position": i, "action": action, "expected_result": ""} for i, action in enumerate(case.steps, 1)]
        if steps and case.expected:
            steps[-1]["expected_result"] = case.expected
        payload: dict = {
            "title": f"{case.id}: {case.title}",
            "preconditions": case.preconditions,
            "postconditions": case.cleanup,
            "steps": steps,
            "tags": [TAG, *case.covers, *case.labels],
        }
        if case.priority in PRIORITIES:
            payload["priority"] = PRIORITIES[case.priority]
        if case.type in TYPES:
            payload["type"] = TYPES[case.type]
        if not steps and case.expected:
            payload["description"] = f"Expected: {case.expected}"
        return payload

    def _page(self, path: str, search: str, **extra: object) -> list[dict]:
        """All entities of a paginated Qase list (limit/offset, 100 per page)."""
        found: list[dict] = []
        offset = 0
        while True:
            data = self.client.request("GET", path, params={"search": search, "limit": 100, "offset": offset, **extra})
            result = data.get("result") or {}
            entities = result.get("entities")
            if not isinstance(entities, list):  # not proof that nothing exists, so nothing may be created
                raise ApiError("Qase answered a search without a list of entities")
            found += entities
            offset += 100
            if len(entities) < 100 or offset >= result.get("filtered", result.get("total", 0)):
                return found

    def find_existing(self, case: TestCaseItem, suite_id: int | None = None) -> str | None:
        """Key of a case that is the same as `case`: same title, same steps, in this run's suite when there is one.

        A case with the same id but another title or other steps (from an earlier run) is a different case."""
        extra = {"suite_id": suite_id} if suite_id is not None else {}
        wanted = self.payload_for(case)
        for entity in self._page(f"/v1/case/{self.project_code}", case.id, **extra):
            if entity.get("title") != wanted["title"]:
                continue
            steps = entity.get("steps")
            if isinstance(steps, list) and [str(x.get("action", "")) for x in steps if isinstance(x, dict)] != list(case.steps):
                continue
            return f"{self.project_code}-{entity['id']}"
        return None

    def ensure_suite(self) -> int | None:
        """Return the id of the suite named `suite_title`, creating it if absent; None when no suite is configured."""
        if not self.suite_title:
            return None
        for entity in self._page(f"/v1/suite/{self.project_code}", self.suite_title):
            if entity.get("title") == self.suite_title:
                return _entity_id(entity, "suite")
        answer = self.client.request("POST", f"/v1/suite/{self.project_code}", body={"title": self.suite_title})
        return _entity_id(answer.get("result"), "suite")

    def publish(self, test_model_markdown: str) -> list[str]:
        """Create one Qase case per test case and return a key or status string for each.

        Entries look like `(dry-run) id`, `(exists) KEY` or a new KEY. On the first API failure it raises
        `PartialFailure` with the keys already created, so a re-run can continue without duplicates.
        """
        ids: list[str] = []
        created: list[str] = []
        existing: list[str] = []
        suite_id: int | None = None
        suite_ready = False
        for case in parse_test_cases(test_model_markdown):
            payload = self.payload_for(case)
            if self.dry_run:
                if self.suite_title:
                    payload["suite_title"] = self.suite_title
                self.payloads.append(payload)
                ids.append(f"(dry-run) {case.id}")
                continue
            try:
                if not suite_ready:
                    suite_id, suite_ready = self.ensure_suite(), True
                found = self.find_existing(case, suite_id)
                if found:
                    self.payloads.append(payload)
                    ids.append(f"(exists) {found}")
                    existing.append(found)
                    continue
                if suite_id is not None:
                    payload["suite_id"] = suite_id
                self.payloads.append(payload)
                result = self.client.request("POST", f"/v1/case/{self.project_code}", body=payload)
                new_id = f"{self.project_code}-{_entity_id(result.get('result'), 'case')}"
            except (ApiError, KeyError, TypeError, ValueError, AttributeError) as exc:
                cause = exc if isinstance(exc, ApiError) else ApiError(f"Qase answered in an unexpected shape ({type(exc).__name__})")
                raise PartialFailure(
                    f"Qase stopped at {case.id}: {cause}. Already created: {', '.join(created) or 'nothing'}",
                    created,
                    case.id,
                    cause,
                    existing,
                ) from exc
            created.append(new_id)
            if self.on_created:
                self.on_created(new_id)
            ids.append(new_id)
        return ids

    def delete_cases(self, keys: list[str], on_deleted: Callable[[str], None]) -> None:
        """Delete cases one by one and call `on_deleted` after each. A case that is already gone counts as deleted.

        A case without the `qa-agent-pipeline` tag stops the cleanup: it is not ours to delete.
        A 404 can also mean no access, so the project itself is asked for first."""
        if keys and not self.dry_run:
            require_project(self.client, f"/v1/project/{self.project_code}", f"Qase project {self.project_code}")
        for key in [] if self.dry_run else keys:
            path = f"/v1/case/{self.project_code}/{key.rsplit('-', 1)[1]}"
            try:
                case = self.client.request("GET", path).get("result") or {}
                if TAG not in [t.get("title") for t in case.get("tags") or [] if isinstance(t, dict)]:
                    raise ApiError(f"Qase: {key} no longer looks like a case created by {TAG}; it was not deleted")
                self.client.request("DELETE", path)
            except NotFound:
                pass
            on_deleted(key)



def _entity_id(entity: object, what: str) -> int:
    """The numeric id of a created Qase entity; an answer without one is an error, not a success."""
    value = entity.get("id") if isinstance(entity, dict) else None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(f"Qase answered without a {what} id")
    return value
