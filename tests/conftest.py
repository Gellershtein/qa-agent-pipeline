"""Shared test setup: the suite never sees the developer's own configuration."""
import os

import pytest

_PREFIXES = ("R2T_", "JIRA_", "CONFLUENCE_", "QASE_", "TELEGRAM_", "ANTHROPIC_")


@pytest.fixture(autouse=True)
def no_personal_configuration(monkeypatch):
    """Ignore `.env` and inherited settings, so a test cannot call a real model or service with real credentials."""
    monkeypatch.setattr("req2test.cli.load_dotenv", lambda: None)
    for name in list(os.environ):
        if name.startswith(_PREFIXES):
            monkeypatch.delenv(name)
