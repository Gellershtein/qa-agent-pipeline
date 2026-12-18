from __future__ import annotations

from .base import TestManagement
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
    ) -> None:
        self.project_code, self.dry_run = project_code, dry_run
        self.client = JsonClient(base_url, {"Token": token}, transport)
        self.payloads: list[dict] = []

    @classmethod
    def from_env(cls, dry_run: bool = True, transport: Transport = urllib_transport) -> "QaseManagement":
        return cls(env("QASE_API_TOKEN"), env("QASE_PROJECT"), dry_run=dry_run, transport=transport)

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

    def publish(self, test_model_markdown: str) -> list[str]:
        ids = []
        for case in parse_test_cases(test_model_markdown):
            payload = self.payload_for(case)
            self.payloads.append(payload)
            if self.dry_run:
                ids.append(f"(dry-run) {case.id}")
                continue
            result = self.client.request("POST", f"/v1/case/{self.project_code}", body=payload)
            ids.append(f"{self.project_code}-{result['result']['id']}")
        return ids
