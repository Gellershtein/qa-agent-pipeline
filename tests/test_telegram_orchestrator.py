"""A stop by the AI orchestrator in a chat: the person learns the reason and can send corrected requirements."""

import json

import pytest

from qa_agent_pipeline.connectors import ConfigError
from qa_agent_pipeline.telegram_bot import Bot, TelegramApi
from test_supervisor import REQUIREMENTS, Scripted
from test_telegram import RU, FakeTelegram, send_and_run


def test_a_stop_by_the_orchestrator_asks_for_corrected_requirements(tmp_path, monkeypatch):
    monkeypatch.setenv("R2T_ORCHESTRATOR", "ai")
    monkeypatch.setenv("TELEGRAM_ON_INJECTION", "flag")
    provider = Scripted({"tasks": ['DECISION: STOP\n- "locked after several errors" | who decides how many']})
    provider.complete = with_intake(provider.complete)
    t = FakeTelegram()
    bot = Bot(TelegramApi("TOKEN", t), provider, {1}, tmp_path, languages=RU)
    send_and_run(bot, t, {"text": REQUIREMENTS})
    assert "who decides how many" in t.texts()[-1]
    assert set(t.buttons()) == {"fix", "stop"}
    run = next(p for p in tmp_path.iterdir() if p.is_dir())
    assert json.loads((run / "run.json").read_text("utf-8"))["status"] == "escalated"
    assert (run / "tasks.rejected.md").exists()


def with_intake(complete):
    """The checks of the incoming text have no agent id: the offline provider answers them."""
    from qa_agent_pipeline.providers import FakeProvider

    def answer(system, prompt, **kwargs):
        return complete(system, prompt) if "agent_id: " in system else FakeProvider().complete(system, prompt)
    return answer


def test_a_wrong_orchestrator_setting_stops_the_start(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN")
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "1")
    monkeypatch.setenv("R2T_ORCHESTRATOR", "robot")
    with pytest.raises(ConfigError, match="R2T_ORCHESTRATOR"):
        Bot.from_env(Scripted())
