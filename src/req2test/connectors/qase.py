from __future__ import annotations

import os

from .base import TestManagement
from .errors import ApiError, PartialFailure
from .http import JsonClient, Transport, env, urllib_transport
from .parse import TestCaseItem, parse_test_cases

TAG = "req2test"


class QaseManagement(TestManagement):
    """Create Qase test cases from the designer's test model. `dry_run` only builds the payloads."""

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
        self.client = JsonClient(base_url, {"Token": token}, transport)
        self.payloads: list[dict] = []

    @classmethod
    def from_env(cls, dry_run: bool = True, transport: Transport = urllib_transport) -> "QaseManagement":
        suite = os.environ.get("QASE_SUITE_TITLE", "").strip() or None
        return cls(env("QASE_API_TOKEN"), env("QASE_PROJECT"), dry_run=dry_run, transport=transport, suite_title=suite)

    @staticmethod
    def payload_for(case: TestCaseItem) -> dict:
        steps = [{"position": i, "action": action, "expected_result": ""} for i, action in enumerate(case.steps, 1)]
        if steps and case.expected:
            steps[-1]["expected_result"] = case.expected
        payload: dict = {
            "title": f"{case.id}: {case.title}",
            "preconditions": case.preconditions,
            "steps": steps,
            "tags": [TAG, *case.covers],
        }
        if not steps and case.expected:
            payload["description"] = f"Expected: {case.expected}"
        return payload

    def _page(self, path: str, search: str) -> list[dict]:
        """All entities of a paginated Qase list (limit/offset, 100 per page)."""
        found: list[dict] = []
        offset = 0
        while True:
            data = self.client.request("GET", path, params={"search": search, "limit": 100, "offset": offset})
            result = data.get("result", {})
            entities = result.get("entities", [])
            found += entities
            offset += 100
            if len(entities) < 100 or offset >= result.get("filtered", result.get("total", 0)):
                return found

    def find_existing(self, case: TestCaseItem) -> str | None:
        for entity in self._page(f"/v1/case/{self.project_code}", case.id):
            if str(entity.get("title", "")).startswith(f"{case.id}:"):
                return f"{self.project_code}-{entity['id']}"
        return None

    def ensure_suite(self) -> int | None:
        if not self.suite_title:
            return None
        for entity in self._page(f"/v1/suite/{self.project_code}", self.suite_title):
            if entity.get("title") == self.suite_title:
                return entity["id"]
        return self.client.request("POST", f"/v1/suite/{self.project_code}", body={"title": self.suite_title})["result"]["id"]

    def publish(self, test_model_markdown: str) -> list[str]:
        ids: list[str] = []
        created: list[str] = []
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
                existing = self.find_existing(case)
                if existing:
                    self.payloads.append(payload)
                    ids.append(f"(exists) {existing}")
                    continue
                if not suite_ready:
                    suite_id, suite_ready = self.ensure_suite(), True
                if suite_id is not None:
                    payload["suite_id"] = suite_id
                self.payloads.append(payload)
                result = self.client.request("POST", f"/v1/case/{self.project_code}", body=payload)
                new_id = f"{self.project_code}-{result['result']['id']}"
            except ApiError as exc:
                raise PartialFailure(
                    f"Qase stopped at {case.id}: {exc}. Already created: {', '.join(created) or 'nothing'}",
                    created,
                    case.id,
                    exc,
                ) from exc
            created.append(new_id)
            ids.append(new_id)
        return ids
