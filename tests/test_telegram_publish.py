"""The bot publishes the finished steps of a run, only when the owner allows it and a person presses the button."""
import json
import threading

import pytest

import req2test.telegram_bot as bot_mod
from req2test.connectors import ApiError, ConfigError
from req2test.providers import FakeProvider
from req2test.publish import PublishBlocked, check_publishable
from req2test.telegram_bot import Bot, TelegramApi
from test_telegram import FakeTelegram, press, send_and_run, wait_until

TEXT = {"text": "Users can log in with email and password and reset it."}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A bot that may publish; the remote systems and the browser are stand-ins that check the real guard first."""
    log = []

    def publish(run, targets, apply, running):
        name = {"jira": "tasks.md", "qase": "test-model.md"}[targets[0]]
        check_publishable(run, (name,), running)
        with pytest.raises(PublishBlocked, match="running, not done"):
            check_publishable(run, (name,))
        (run / "published.json").write_text("{}")
        log.append(targets[0])
        return {targets[0]: ["PROJ-1", "PROJ-2"]}

    def picture(run, target):
        (run / f"{target}.png").write_bytes(b"png " + target.encode())
        return run / f"{target}.png"

    details = threading.Event()
    monkeypatch.setattr(bot_mod, "publish_run", publish)
    monkeypatch.setattr(bot_mod, "capture_list", picture)
    monkeypatch.setattr(bot_mod, "capture", lambda run: details.set() or {"jira": ["PROJ-1", "PROJ-2"]})
    monkeypatch.setattr(bot_mod, "signed_in", lambda: True)
    t = FakeTelegram()
    return Bot(TelegramApi("TOKEN", t), FakeProvider(), {1}, tmp_path, publish=True), t, log, details


def test_each_target_is_published_after_its_step_with_a_picture(world):
    bot, t, log, details = world
    session = send_and_run(bot, t, TEXT, "pub")
    session.thread.join(5)
    assert log == ["jira", "qase"] and details.wait(5)
    order = [n for n, b in t.calls if n in ("sendPhoto", "sendDocument")]
    assert order == ["sendDocument", "sendDocument", "sendPhoto", "sendDocument", "sendPhoto", *["sendDocument"] * 3]
    first = t.sent("sendPhoto")[0]
    assert b'name="photo"; filename="jira.png"' in first and "Задачи в Jira: 2, PROJ-1 … PROJ-2".encode() in first
    progress = json.loads(t.sent("editMessageText")[-1])["text"]
    assert "✅ Задачи в Jira" in progress and "✅ Кейсы в Qase" in progress
    wait_until(lambda: any("Подробные снимки" in x for x in t.texts()))


def test_a_plain_run_publishes_nothing(world):
    bot, t, log, _ = world
    send_and_run(bot, t, TEXT, "all")
    assert log == [] and not t.sent("sendPhoto") and "Jira" not in json.loads(t.sent("editMessageText")[-1])["text"]


def test_step_by_step_publishes_only_what_was_pressed(world):
    bot, t, log, _ = world
    session = send_and_run(bot, t, TEXT, "steps")
    for action in ("next", "publish", "rest"):
        wait_until(lambda: session.waiting and session.waiting in t.buttons().get("next", ""))
        assert ("publish" in t.buttons()) == (action != "next")
        press(bot, t.buttons()[action])
    session.thread.join(5)
    assert log == ["jira"]


def test_a_failed_publish_does_not_end_the_run(world, monkeypatch):
    bot, t, _, _ = world

    def fail(*args, **kwargs):
        raise ApiError("Jira said no")

    monkeypatch.setattr(bot_mod, "publish_run", fail)
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    assert any("Jira said no" in x and "Прогон продолжается" in x for x in t.texts())
    assert t.texts()[-1].startswith("Готово") and not t.sent("sendPhoto")


def test_without_a_picture_the_keys_are_still_sent(world, monkeypatch):
    bot, t, _, _ = world

    def no_picture(run, target):
        raise ConfigError("no browser")

    monkeypatch.setattr(bot_mod, "capture_list", no_picture)
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    assert any("Кейсы в Qase: 2" in x and "не удалось" in x for x in t.texts())


def test_publishing_is_off_unless_the_owner_turns_it_on(tmp_path, monkeypatch):
    t = FakeTelegram()
    bot = Bot(TelegramApi("TOKEN", t), FakeProvider(), {1}, tmp_path)
    bot.handle({"message": {"chat": {"id": 1}, **TEXT}})
    assert "pub" not in t.buttons()
    press(bot, "pub:" + bot.sessions[1].id)  # a forged button
    assert not bot.sessions[1].thread
    monkeypatch.setenv("TELEGRAM_PUBLISH", "yes")
    with pytest.raises(ConfigError, match="on or off"):
        bot_mod._publish_from_env()


def test_the_greeting_says_what_the_bot_is_for_and_whether_it_publishes(world, tmp_path):
    bot, t, _, _ = world
    bot.handle({"message": {"chat": {"id": 1}, "text": "/start"}})
    assert "помощник тестировщика" in t.texts()[-1] and bot_mod.PUBLISH_ON in t.texts()[-1] and "example" in t.buttons()
    quiet = FakeTelegram()
    Bot(TelegramApi("TOKEN", quiet), FakeProvider(), {1}, tmp_path).handle({"message": {"chat": {"id": 1}, "text": "/start"}})
    assert bot_mod.PUBLISH_OFF in quiet.texts()[-1]


def test_the_descriptions_fit_the_limits_of_telegram(world):
    bot, t, _, _ = world
    bot.prepare()
    assert len(bot_mod.ABOUT) <= 512 and len(bot_mod.ABOUT_SHORT) <= 120
    assert t.sent("setMyDescription") and t.sent("setMyShortDescription")
