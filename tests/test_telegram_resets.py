"""One lost connection must not lose a message, a file or a document."""

import json

import pytest

from qa_agent_pipeline import telegram_bot
from qa_agent_pipeline.connectors.errors import ApiError, NetworkError
from qa_agent_pipeline.telegram_bot import TelegramApi
from test_telegram import FakeTelegram, make_bot, press, send_and_run

TEXT = "Users can log in with email and password."


class Resets(FakeTelegram):
    """Loses the connection on the first try of every request whose method is listed (`file` is a download)."""

    def __init__(self, *methods, times=1, **kwargs):
        super().__init__(**kwargs)
        self.methods, self.times, self.lost = methods, times, {}

    def __call__(self, method, url, headers, body):
        name = "file" if "/file/bot" in url else url.rsplit("/", 1)[-1]
        # the boundary of an upload is made once, so a repeated request has the same body
        if name in self.methods and self.lost.get((name, body), 0) < self.times:
            self.lost[name, body] = self.lost.get((name, body), 0) + 1
            raise NetworkError("connection reset by peer")
        return super().__call__(method, url, headers, body)


def test_a_run_reaches_the_chat_when_every_request_is_reset_once(tmp_path):
    t = Resets("sendMessage", "sendDocument", "editMessageText", "deleteMessage")
    send_and_run(make_bot(tmp_path, t), t, {"text": TEXT})
    assert t.file_names() == ["review.md", "tasks.md", "test-model.md", "autotests.zip", "MISSING.md", "autotests-review.md", "report.md"]
    assert t.texts()[-1].startswith("Готово")


def test_a_document_survives_a_reset_of_its_download(tmp_path):
    t = Resets("getFile", "file", files={"req.md": TEXT.encode()})
    bot = make_bot(tmp_path, t)
    bot.handle({"message": {"chat": {"id": 1}, "document": {"file_id": "F", "file_name": "req.md", "file_size": 60}}})
    assert bot.sessions[1].requirements == TEXT and "all" in t.buttons()


def test_the_client_gives_up_after_the_last_pause():
    t = Resets("sendMessage", times=99)
    with pytest.raises(ApiError):
        TelegramApi("TOKEN", t).call("sendMessage", {"text": "x"})
    assert list(t.lost.values()) == [3]


def test_polling_is_repeated_by_its_own_loop_only():
    t = Resets("getUpdates", times=99)
    with pytest.raises(ApiError):
        TelegramApi("TOKEN", t).call("getUpdates")
    assert list(t.lost.values()) == [1]


def test_a_crash_of_the_browser_does_not_end_the_run(tmp_path, monkeypatch):
    def crash(*args):
        raise RuntimeError("the page crashed")

    monkeypatch.setattr(telegram_bot, "publish_run", lambda run, targets, **kwargs: {targets[0]: ["PROJ-1", "PROJ-2"]})
    monkeypatch.setattr(telegram_bot, "signed_in", lambda: True)
    monkeypatch.setattr(telegram_bot, "capture_list", crash)
    t = FakeTelegram()
    bot = make_bot(tmp_path, t)
    bot.publish = True
    bot.handle({"message": {"chat": {"id": 1}, "text": TEXT}})
    session = bot.sessions[1]
    press(bot, t.buttons()["pub"])
    session.thread.join(5)
    assert any("PROJ-1 ... PROJ-2" in text for text in t.texts()) and t.texts()[-1].startswith("Готово")


def test_the_stop_button_of_an_earlier_run_does_not_speak_for_the_running_one(tmp_path):
    t = FakeTelegram()
    bot = make_bot(tmp_path, t)
    session = send_and_run(bot, t, {"text": TEXT}, action="steps")
    before = len(t.texts())
    press(bot, "stop")
    assert json.loads(t.sent("answerCallbackQuery")[-1])["text"] == "Эта кнопка уже не действует"
    assert not any("ничего" in text.lower() for text in t.texts()[before:])
    bot._cancel(1)
    session.thread.join(5)
