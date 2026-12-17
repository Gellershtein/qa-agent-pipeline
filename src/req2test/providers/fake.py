from __future__ import annotations

import re

from .base import LLMProvider, LLMResponse

_CANNED = {
    "review": (
        "## Summary\nRequirements are mostly clear.\n\n"
        "## Findings\n- R-1: login error text is not specified.\n\n"
        "## Open questions\n- What is the lockout threshold?\n\n"
        "## Verdict\nREADY\n"
    ),
    "tasks": (
        "## Tasks\n1. Clarify lockout threshold - ask the analyst, resolves R-2.\n"
        "2. Specify the login error text - needed for the negative test, resolves R-1.\n"
    ),
    "test-model": (
        "## Test model\nFeature: login. Partitions: valid, invalid, locked.\n\n"
        "## Test cases\n"
        "### TC-1: Valid credentials open the dashboard\n"
        "- Preconditions: user exists and is active\n"
        "- Steps:\n  1. Open the login page\n  2. Enter valid email and password\n  3. Press Sign in\n"
        "- Expected: the dashboard opens\n"
        "- Covers: R-3\n\n"
        "### TC-2: Wrong password shows an error\n"
        "- Preconditions: user exists\n"
        "- Steps:\n  1. Open the login page\n  2. Enter a wrong password\n  3. Press Sign in\n"
        "- Expected: an error message is shown and the user stays on the login page\n"
        "- Covers: R-1\n\n"
        "## Coverage\nR-1 -> TC-2\n"
    ),
    "report": (
        "## Summary\nPipeline finished.\n\n## Coverage\nAll requirements mapped.\n\n"
        "## Risks\nLockout threshold unknown.\n\n## Next steps\nClose the open questions.\n"
    ),
}


class FakeProvider(LLMProvider):
    """Deterministic offline provider for tests and demos. Picks output by `agent_id:` in the system prompt."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str, *, max_tokens: int = 4096) -> LLMResponse:
        self.calls.append((system, prompt))
        m = re.search(r"agent_id:\s*(\S+)", system)
        agent_id = m.group(1) if m else ""
        return LLMResponse(_CANNED.get(agent_id, "## Summary\nunknown agent\n"), self.name, "fake-1")
