"""Offline, deterministic backend for tests, demos and CI.

It returns canned markdown that follows each agent's output format, so the whole flow (review -> tasks -> test
model -> autotests -> report) runs without a network or a model. Never used for real work."""

from __future__ import annotations

import re

from .base import LLMProvider, LLMResponse

# agent id (from the `agent_id:` line of the system prompt) -> the canned answer for that step.
_CANNED = {
    "intake": "REQUIREMENTS",
    "intake-steering": "CLEAN",
    "blocker-check": "OPEN",
    "orchestrator": "DECISION: ACCEPT",
    "review": (
        "## Summary\nRequirements are mostly clear.\n\n"
        "## Findings\n- F-1 [major] (R-1) \"shows an error\": the login error text is not specified.\n\n"
        "## Open questions\n- Q-1: What is the lockout threshold?\n\n"
        "## Verdict\nREADY\n"
    ),
    "tasks": (
        "## Tasks\n1. Clarify lockout threshold - ask the analyst (Q-1, R-2).\n"
        "2. Specify the login error text - needed for the negative test (F-1, R-1).\n"
    ),
    "test-model": (
        "## Test model\nFeature: login. Partitions: valid, invalid, locked.\n\n"
        "## Test cases\n"
        "### TC-1: Valid credentials open the dashboard\n"
        "- Priority: high\n- Level: acceptance\n- Type: functional\n- Technique: use case\n"
        "- Preconditions: user exists and is active\n"
        "- Steps:\n  1. Open the login page\n  2. Enter valid email and password\n  3. Press Sign in\n"
        "- Expected: the dashboard opens\n"
        "- Postconditions: sign the user out\n"
        "- Covers: R-3\n\n"
        "### TC-2: Wrong password shows an error\n"
        "- Priority: medium\n- Level: system\n- Type: functional\n- Technique: equivalence partitioning\n"
        "- Preconditions: user exists\n"
        "- Steps:\n  1. Open the login page\n  2. Enter a wrong password\n  3. Press Sign in\n"
        "- Expected: an error message is shown and the user stays on the login page\n"
        "- Postconditions: none\n"
        "- Covers: R-1\n\n"
        "## Coverage\nR-1: TC-2\nR-3: TC-1\n"
    ),
    "autotests": (
        "## Autotests\n"
        "### tests/test_tc_1_valid_login.py\n```python\nimport pytest\n\n\n"
        "def test_tc_1_valid_login(app):\n    \"\"\"TC-1: Valid credentials open the dashboard. Covers: R-3\"\"\"\n"
        "    base_url = app.setting(\"base_url\")\n    if not base_url:\n"
        "        pytest.skip(\"missing input: base_url (see MISSING.md)\")\n"
        "    # Step 1: open the login page\n    # TODO: app.open_login(base_url)\n    assert app.dashboard_is_open(), \"the dashboard opens\"\n```\n\n"
        "### tests/test_tc_2_wrong_password.py\n```python\nimport pytest\n\n\n"
        "def test_tc_2_wrong_password(app):\n    \"\"\"TC-2: Wrong password shows an error. Covers: R-1\"\"\"\n"
        "    base_url = app.setting(\"base_url\")\n    if not base_url:\n"
        "        pytest.skip(\"missing input: base_url (see MISSING.md)\")\n"
        "    # Step 1: enter a wrong password\n    # TODO: app.login('user', 'bad')\n    assert app.error_is_shown(), \"an error is shown\"\n```\n\n"
        "## Missing inputs\n"
        "- base_url of the application under test - TC-1, TC-2 (every test opens the login page)\n"
        "- credentials of an active test user (setting `test_user`) - TC-1\n"
    ),
    "autotests-review": (
        "## Summary\nSkeletons follow the test cases.\n\n"
        "## Issues\n- [low] TC-2: the error text is not compared -> assert the exact message\n\n"
        "## Traceability\nTC-1: covered - all steps present\nTC-2: partial - the error text is not compared\n"
    ),
    "report": (
        "## Summary\nPipeline finished.\n\n## Coverage\nAll requirements mapped.\n\n"
        "## Risks\n- [medium] The lockout threshold is unknown (Q-1, R-2).\n\n## Next steps\n1. Close the open questions.\n"
    ),
}


class FakeProvider(LLMProvider):
    """Deterministic offline provider for tests and demos. Picks output by `agent_id:` in the system prompt."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        """Record the call in `self.calls` (for assertions) and return the canned answer for the agent id found in `system`."""
        self.calls.append((system, prompt))
        m = re.search(r"agent_id:\s*(\S+)", system)
        agent_id = m.group(1) if m else ""
        return LLMResponse(_CANNED.get(agent_id, "## Summary\nunknown agent\n"), self.name, "fake-1")
