"""Shared test setup: the suite never sees the developer's own configuration."""
import os

import pytest

_PREFIXES = ("R2T_", "JIRA_", "CONFLUENCE_", "QASE_", "TELEGRAM_", "ANTHROPIC_")


@pytest.fixture(autouse=True)
def no_personal_configuration(monkeypatch, tmp_path_factory):
    """Ignore `.env` and inherited settings, so a test cannot call a real model or service with real credentials."""
    monkeypatch.setattr("qa_agent_pipeline.cli.load_dotenv", lambda: None)
    for name in list(os.environ):
        if name.startswith(_PREFIXES):
            monkeypatch.delenv(name)
    # and no test may use the signed-in browser of the person who runs the tests
    monkeypatch.setenv("R2T_BROWSER_PROFILE", str(tmp_path_factory.getbasetemp() / "no-profile"))
    # a lost connection is tried again at once
    monkeypatch.setattr("qa_agent_pipeline.telegram_api.RETRY_PAUSES", (0, 0))
    # nobody answers the questions of the review in most tests: go on at once
    monkeypatch.setattr("qa_agent_pipeline.telegram_bot.QUESTIONS_TIMEOUT", 0.01)
    monkeypatch.setattr("qa_agent_pipeline.telegram_bot.PUBLISH_TIMEOUT", 0.01)
