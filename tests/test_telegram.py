import json

import pytest

from req2test.connectors import ConfigError
from req2test.providers import FakeProvider
from req2test.telegram_bot import Bot, TelegramApi


class FakeTelegram:
    """Records every request and answers like the Telegram Bot API."""

    def __init__(self, files=None):
        self.calls = []
        self.files = files or {}

    def __call__(self, method, url, headers, body):
        name = url.rsplit("/", 1)[-1]
        self.calls.append((name, body))
        if "/file/bot" in url:
            return 200, self.files[url.split("/")[-1]]
        if name == "getFile":
            return 200, json.dumps({"ok": True, "result": {"file_path": "docs/req.md"}}).encode()
        return 200, json.dumps({"ok": True, "result": []}).encode()

    def sent(self, kind):
        return [b for n, b in self.calls if n == kind]


def make_bot(tmp_path, transport, allowed=frozenset({1})):
    return Bot(TelegramApi("TOKEN", transport), FakeProvider(), set(allowed), tmp_path)


def test_refuses_to_start_without_an_allow_list(tmp_path):
    with pytest.raises(ConfigError):
        Bot(TelegramApi("T", FakeTelegram()), FakeProvider(), set(), tmp_path)


def test_ignores_chats_that_are_not_allowed(tmp_path):
    t = FakeTelegram()
    make_bot(tmp_path, t).handle({"message": {"chat": {"id": 999}, "text": "Users can log in with email and password."}})
    assert t.calls == []


def test_help_and_short_text_get_guidance(tmp_path):
    t = FakeTelegram()
    bot = make_bot(tmp_path, t)
    bot.handle({"message": {"chat": {"id": 1}, "text": "/start"}})
    bot.handle({"message": {"chat": {"id": 1}, "text": "hi"}})
    assert len(t.sent("sendMessage")) == 2 and not t.sent("sendDocument")


def test_text_requirements_run_the_pipeline_and_send_artifacts(tmp_path):
    t = FakeTelegram()
    make_bot(tmp_path, t).handle(
        {"message": {"chat": {"id": 1}, "text": "Users can log in. Support: help@corp.com, call +7 916 123 45 67."}}
    )
    documents = t.sent("sendDocument")
    names = [d.split(b'filename="')[1].split(b'"')[0].decode() for d in documents]
    assert names == ["review.md", "tasks.md", "test-model.md", "autotests-review.md", "report.md", "autotests.zip"]
    assert any(b"Masked 2" in m for m in t.sent("sendMessage"))


def test_document_upload_is_downloaded_and_processed(tmp_path):
    t = FakeTelegram(files={"req.md": b"Users can log in with email and password and reset it."})
    make_bot(tmp_path, t).handle(
        {"message": {"chat": {"id": 1}, "document": {"file_id": "F", "file_name": "req.md", "file_size": 60}}}
    )
    assert t.sent("getFile") and len(t.sent("sendDocument")) == 6


def test_oversized_or_wrong_type_files_are_rejected(tmp_path):
    t = FakeTelegram()
    bot = make_bot(tmp_path, t)
    bot.handle({"message": {"chat": {"id": 1}, "document": {"file_id": "F", "file_name": "x.exe", "file_size": 10}}})
    bot.handle({"message": {"chat": {"id": 1}, "document": {"file_id": "F", "file_name": "big.md", "file_size": 10**7}}})
    assert not t.sent("getFile") and not t.sent("sendDocument") and len(t.sent("sendMessage")) == 2
