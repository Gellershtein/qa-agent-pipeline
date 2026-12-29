"""The bot publishes the finished steps of a run, only when the owner allows it and a person presses the button."""
import json
import threading

import pytest

import qa_agent_pipeline.telegram_bot as bot_mod
from qa_agent_pipeline import bot_results
from qa_agent_pipeline.connectors import ApiError, ConfigError
from qa_agent_pipeline.connectors.errors import NothingCreated, PartialFailure
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.publish import PublishBlocked, check_publishable
from qa_agent_pipeline.bot_texts import TEXTS
from qa_agent_pipeline.telegram_bot import Bot, TelegramApi
from test_telegram import FakeTelegram, press, send_and_run, wait_until

TEXT = {"text": "Users can log in with email and password and reset it."}

RU = {1: "ru"}  # this chat has chosen its language


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A bot that may publish; the remote systems and the browser are stand-ins that check the real guard first."""
    log = []

    def publish(run, targets, apply, running):
        name = {"jira": "tasks.md", "qase": "test-model.md"}[targets[0]]
        check_publishable(run, (name,), running)
        if not running:
            return done(run, targets)
        with pytest.raises(PublishBlocked, match="running, not done"):
            check_publishable(run, (name,))
        return done(run, targets)

    def done(run, targets):
        (run / "published.json").write_text("{}")
        log.append(targets[0])
        return {targets[0]: ["PROJ-1", "PROJ-2"]}

    def picture(run, target):
        (run / f"{target}.png").write_bytes(b"png " + target.encode())
        return run / f"{target}.png"

    details = threading.Event()

    def cards(run):
        for key in ("jira/PROJ-1", "qase/DEMO-1"):
            (run / "evidence" / key).parent.mkdir(parents=True, exist_ok=True)
            (run / "evidence" / f"{key}.png").write_bytes(b"png")
        details.set()

    monkeypatch.setattr(bot_results, "publish_run", publish)
    monkeypatch.setattr(bot_results, "capture_list", picture)
    monkeypatch.setattr(bot_results, "capture", cards)
    monkeypatch.setattr(bot_results, "signed_in", lambda: True)
    t = FakeTelegram()
    return Bot(TelegramApi("TOKEN", t), FakeProvider(), {1}, tmp_path, publish=True, languages=RU), t, log, details


def test_each_target_is_published_after_its_step_with_a_picture(world):
    bot, t, log, details = world
    session = send_and_run(bot, t, TEXT, "pub")
    session.thread.join(5)
    assert log == ["jira", "qase"] and details.wait(5)
    order = [n for n, b in t.calls if n in ("sendPhoto", "sendDocument")]
    assert order == ["sendDocument", "sendDocument", "sendPhoto", "sendDocument", "sendPhoto", *["sendDocument"] * 5]
    first = t.sent("sendPhoto")[0]
    assert b'name="photo"; filename="jira.png"' in first and "Завёл в Jira задачи из tasks.md: 2, PROJ-1 … PROJ-2".encode() in first
    progress = t.texts()[-1]
    assert "✅ Задачи в Jira" in progress and "✅ Кейсы в Qase" in progress and "✅ Подробные снимки карточек" in progress
    archive = t.sent("sendDocument")[-1]
    assert t.file_names()[-1] == "evidence.zip" and b"jira/PROJ-1.png" in archive and b"qase/DEMO-1.png" in archive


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

    monkeypatch.setattr(bot_results, "publish_run", fail)
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    assert any("Jira said no" in x and "Прогон продолжается" in x for x in t.texts())
    assert t.texts()[-1].startswith("Готово") and not t.sent("sendPhoto")


def test_without_a_picture_the_keys_are_still_sent(world, monkeypatch):
    bot, t, _, _ = world

    def no_picture(run, target):
        raise ConfigError("no browser")

    monkeypatch.setattr(bot_results, "capture_list", no_picture)
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    assert any("Завёл в Qase тест-кейсы из test-model.md: 2" in x and "не удалось" in x for x in t.texts())


def test_publishing_is_off_unless_the_owner_turns_it_on(tmp_path, monkeypatch):
    t = FakeTelegram()
    bot = Bot(TelegramApi("TOKEN", t), FakeProvider(), {1}, tmp_path, languages=RU)
    bot.handle({"message": {"chat": {"id": 1}, **TEXT}})
    assert "pub" not in t.buttons()
    press(bot, "pub:" + bot.sessions[1].id)  # a forged button
    assert not bot.sessions[1].thread
    monkeypatch.setenv("TELEGRAM_PUBLISH", "yes")
    with pytest.raises(ConfigError, match="on or off"):
        bot_mod.publish_from_env()


def test_the_greeting_says_what_the_bot_is_for_and_whether_it_publishes(world, tmp_path):
    bot, t, _, _ = world
    bot.handle({"message": {"chat": {"id": 1}, "text": "/start"}})
    assert "помощник тестировщика" in t.texts()[-1] and TEXTS["ru"]["publish.on"] in t.texts()[-1]
    quiet = FakeTelegram()
    Bot(TelegramApi("TOKEN", quiet), FakeProvider(), {1}, tmp_path, languages=RU).handle({"message": {"chat": {"id": 1}, "text": "/start"}})
    assert TEXTS["ru"]["publish.off"] in quiet.texts()[-1]


def test_the_descriptions_fit_the_limits_of_telegram(world):
    bot, t, _, _ = world
    bot.prepare()
    for texts in TEXTS.values():
        assert len(texts["about"]) <= 512 and len(texts["about.short"]) <= 120
    assert t.sent("setMyDescription") and t.sent("setMyShortDescription")


def test_the_state_of_the_run_is_always_the_last_message(world):
    bot, t, _, _ = world
    session = send_and_run(bot, t, TEXT, "steps")
    for _ in range(5):
        wait_until(lambda: session.waiting and session.waiting in t.buttons().get("next", ""))
        names = [n for n, _ in t.calls]
        last_file = max(i for i, n in enumerate(names) if n in ("sendDocument", "sendPhoto"))
        moved = [json.loads(b) for n, b in t.calls[last_file:] if n == "sendMessage"]
        assert moved[0]["text"].startswith("Прогон") and moved[0]["disable_notification"]
        assert "deleteMessage" in names[last_file:]
        press(bot, t.buttons()["next"])
    session.thread.join(5)
    assert t.texts()[-1].startswith("Готово") and "✅ Отчёт" in t.texts()[-1]


def test_every_file_says_what_it_is_and_gives_its_numbers(world):
    bot, t, _, _ = world
    send_and_run(bot, t, TEXT, "all")
    review, tasks, model, code, gaps, code_review, report = (b.decode("utf-8", "replace") for b in t.sent("sendDocument"))
    assert "Ревью требований" in review and "Замечаний: 1 (блокеров 0, серьёзных 1, мелких 0), вопросов: 1. Вердикт: можно продолжать." in review
    assert "Задач: 2." in tasks and "Кейсов: 2" in model and "Файлов: 2" in code and "Не запускались" in code and "Чего не хватает" in gaps
    assert "Шаги кейсов в коде: 2 (полностью 1, частично 1, нет 0)" in code_review and "Отчёт: итог" in report


@pytest.mark.parametrize("way", ["all", "cases"])
def test_a_finished_run_can_be_published_with_a_button(world, way):
    bot, t, log, _ = world
    send_and_run(bot, t, TEXT, way).thread.join(5)
    assert "В Jira и Qase ничего не заведено" in t.texts()[-1] and log == []
    button = t.buttons()["post"]
    press(bot, button)
    wait_until(lambda: not bot.sessions and "Заведено" in t.texts()[-1])
    assert log == ["jira", "qase"] and len(t.sent("sendPhoto")) == 2 and t.file_names()[-1] == "evidence.zip"
    assert "задачи в Jira (2), тест-кейсы в Qase (2)" in t.texts()[-1]
    press(bot, button)  # a second press creates nothing
    assert json.loads(t.sent("answerCallbackQuery")[-1])["text"] == "Эта кнопка уже не действует" and log == ["jira", "qase"]


def test_a_run_with_publishing_says_what_comes_next_and_what_was_created(world):
    bot, t, _, _ = world
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    captions = [b.decode("utf-8", "replace") for b in t.sent("sendDocument")]
    assert "заведу такие же задачи в Jira" in captions[1] and "заведу такие же тест-кейсы в Qase" in captions[2]
    assert "Подтверждение на снимке" in t.sent("sendPhoto")[0].decode("utf-8", "replace")
    assert "Заведено: задачи в Jira (2), тест-кейсы в Qase (2)" in t.texts()[-1] and "post" not in t.buttons()


def test_a_review_only_run_has_nothing_to_publish(world):
    bot, t, _, _ = world
    send_and_run(bot, t, TEXT, "check").thread.join(5)
    assert "post" not in t.buttons()


def test_the_run_asks_after_the_step_and_waits_for_the_decision(world):
    bot, t, log, _ = world
    bot.publish_timeout = 5.0
    session = send_and_run(bot, t, TEXT, "cases")
    wait_until(lambda: session.waiting and session.waiting in t.buttons().get("publish", ""))
    assert "Завести такие же в Jira?" in t.texts()[-1] and t.file_names()[-1] == "tasks.md" and log == []
    press(bot, t.buttons()["publish"])
    wait_until(lambda: session.asked == "test-model" and session.waiting and session.waiting in t.buttons().get("skip", ""))
    assert log == ["jira"] and "Завести такие же в Qase?" in t.texts()[-1]
    press(bot, t.buttons()["skip"])
    session.thread.join(5)
    assert log == ["jira"] and "Заведено: задачи в Jira (2)." in t.texts()[-1]
    assert "post" not in t.buttons()  # a declined target is not offered again


def test_step_by_step_does_not_ask_twice(world):
    bot, t, log, _ = world
    bot.publish_timeout = 5.0
    session = send_and_run(bot, t, TEXT, "steps")
    wait_until(lambda: session.waiting and session.waiting in t.buttons().get("rest", ""))
    press(bot, t.buttons()["rest"])
    session.thread.join(5)
    assert not session.thread.is_alive() and log == [] and "post" in t.buttons()


def test_a_button_at_the_end_of_the_wait_creates_nothing_elsewhere(world):
    bot, t, log, _ = world
    bot.publish_timeout = 0.05
    real, late = t.__class__.__call__, []

    class Late(FakeTelegram):
        """The button is pressed while the buttons of the closed question are being removed."""

        def __call__(self, method, url, headers, body):
            session = bot.sessions.get(1)
            if url.endswith("editMessageReplyMarkup") and session and session.asked == "tasks" and not late:
                late.append(self.buttons()["publish"])
                press(bot, late[0])
            return real(self, method, url, headers, body)

    t = Late()
    bot.api = TelegramApi("TOKEN", t)
    send_and_run(bot, t, TEXT, "cases").thread.join(5)
    assert late and log == []
    assert "Эта кнопка уже не действует" in [json.loads(b)["text"] for b in t.sent("answerCallbackQuery")]


def test_a_cancel_stops_publishing_after_the_run(world, monkeypatch):
    bot, t, log, _ = world
    publish = bot_results.publish_run

    def cancelled_meanwhile(run, targets, **kwargs):
        keys = publish(run, targets, **kwargs)
        if len(log) == 1:
            bot.handle({"message": {"chat": {"id": 1}, "text": "/cancel"}})
        return keys

    send_and_run(bot, t, TEXT, "cases").thread.join(5)
    monkeypatch.setattr(bot_results, "publish_run", cancelled_meanwhile)
    press(bot, t.buttons()["post"])
    wait_until(lambda: not bot.sessions and "Заведено" in t.texts()[-1])
    assert log == ["jira"] and "Остановлено" in t.texts()[-1] and "задачи в Jira (2)." in t.texts()[-1]
    assert "evidence.zip" not in t.file_names()
    press(bot, t.buttons()["post"])  # what is left can still be created
    wait_until(lambda: not bot.sessions and "тест-кейсы в Qase (2)" in t.texts()[-1])
    assert log == ["jira", "qase"] and "Остановлено" not in t.texts()[-1]


def test_a_target_that_failed_before_anything_was_created_can_be_repeated(world, monkeypatch):
    bot, t, log, _ = world
    publish = bot_results.publish_run

    def no_jira(run, targets, **kwargs):
        if targets == ("jira",):
            raise NothingCreated("the agent did not start")
        return publish(run, targets, **kwargs)

    monkeypatch.setattr(bot_results, "publish_run", no_jira)
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    assert log == ["qase"]
    button = t.buttons()["post"]
    press(bot, button)  # it fails again and is offered again
    wait_until(lambda: not bot.sessions and "post" in t.buttons() and len(t.sent("answerCallbackQuery")) == 2)
    wait_until(lambda: sum("the agent did not start" in x for x in t.texts()) == 2 and "Заведено" in t.texts()[-1])
    monkeypatch.setattr(bot_results, "publish_run", publish)
    press(bot, t.buttons()["post"])
    wait_until(lambda: not bot.sessions and "задачи в Jira (2)" in t.texts()[-1])
    assert log == ["qase", "jira"] and "post" not in json.loads(t.sent("sendMessage")[-1]).get("reply_markup", {})


@pytest.mark.parametrize("error, count", [
    (PartialFailure("cut off", ["PROJ-1"]), "Точно создано: 1"),
    (PartialFailure("cut off", []), "Точно создано: 0"),
    (ApiError("cut off"), "Точно создано: 0"),
])
def test_a_broken_off_write_is_reported_and_not_repeated(world, monkeypatch, error, count):
    bot, t, _, _ = world

    def fail(run, targets, **kwargs):
        raise error

    monkeypatch.setattr(bot_results, "publish_run", fail)
    send_and_run(bot, t, TEXT, "pub").thread.join(5)
    last = t.texts()[-1]
    assert "Задачи в Jira" in last and count in last and "ничего не заведено" not in last
    assert "post" not in json.dumps(json.loads(t.sent("sendMessage")[-1]))


def test_publishing_an_earlier_run_does_not_drop_new_requirements(world):
    bot, t, log, _ = world
    send_and_run(bot, t, TEXT, "cases").thread.join(5)
    post = t.buttons()["post"]
    bot.handle({"message": {"chat": {"id": 1}, "text": "Another document: users can put items into the cart."}})
    draft, dropped = bot.sessions[1], len(t.sent("editMessageReplyMarkup"))
    press(bot, post)
    assert bot.sessions[1] is draft and log == [] and len(t.sent("editMessageReplyMarkup")) == dropped
    assert "новые требования" in json.loads(t.sent("answerCallbackQuery")[-1])["text"]
    press(bot, t.buttons()["cancel"])
    press(bot, post)
    wait_until(lambda: not bot.sessions and "Заведено" in t.texts()[-1])
    assert log == ["jira", "qase"]
