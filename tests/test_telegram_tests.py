"""The bot executes the generated tests only on a site that the owner allowed."""
import json

import pytest

import qa_agent_pipeline.telegram_bot as bot_mod
from qa_agent_pipeline import bot_results
from qa_agent_pipeline.connectors import ConfigError
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.telegram_bot import Bot, TelegramApi
from test_telegram import FakeTelegram, send_and_run

RU = {1: "ru", 2: "ru"}  # these chats have chosen their language

HOSTS = frozenset({"shop.example.com"})
TEXT = {"text": "Site: https://shop.example.com/start. Users can log in with email and password."}
COUNTS = {"passed": 3, "failed": 1, "blocked": 1, "draft": 0, "missing-input": 0, "skipped": 0, "error": 0}


def make(tmp_path, monkeypatch, result=None):
    calls = []

    def run_tests(run, url, **kw):
        calls.append(url)
        if result:
            raise result
        (run / "test-run").mkdir()
        (run / "test-run" / "test_tc_4_empty.png").write_bytes(b"png")
        (run / "test-run.md").write_text("# Test run")
        failed = {"test": "tests/test_tc_4_empty.py::test_tc_4_empty", "state": "failed", "detail": "AssertionError: Checkout is disabled"}
        return {"url": url, "counts": COUNTS, "results": [failed], "timed_out": False}

    monkeypatch.setattr(bot_results, "run_tests", run_tests)
    t = FakeTelegram()
    return Bot(TelegramApi("TOKEN", t), FakeProvider(), {1}, tmp_path, test_hosts=HOSTS, languages=RU), t, calls


def test_the_result_and_the_picture_of_a_failed_test_are_sent(tmp_path, monkeypatch):
    bot, t, calls = make(tmp_path, monkeypatch)
    send_and_run(bot, t, TEXT)
    assert calls == ["https://shop.example.com/"] and t.file_names()[-1] == "test-run.md"
    assert any("прошли: 3" in x and "TC-4: Checkout is disabled" in x and "ещё не дефект" in x for x in t.texts())
    assert "TC-4: Checkout is disabled" in t.sent("sendPhoto")[0].decode() and t.texts()[-1].startswith("Готово")
    assert "✅ Запуск автотестов" in json.loads(t.sent("editMessageText")[-1])["text"]


def test_other_sites_are_never_tested(tmp_path, monkeypatch):
    bot, t, calls = make(tmp_path, monkeypatch)
    send_and_run(bot, t, {"text": "Site: https://other.example.com/. Users can log in with email and password."})
    assert calls == [] and "Запуск автотестов" not in json.loads(t.sent("editMessageText")[-1])["text"]
    for text in ("http://shop.example.com/", "https://shop.example.com.evil.example/", "https://shop.example.com@evil.example/", "https://shop.example.com:8443/"):
        assert bot_mod.tested_site(text, HOSTS) == ""


@pytest.mark.parametrize("text", [
    "[https://shop.example.com](https://shop.example.com)", "<https://shop.example.com/cart>", "(https://shop.example.com).",
    "https://[shop]/ is wrong, https://shop.example.com/ is right", "`https://shop.example.com`",
])
def test_an_address_in_markup_is_found_and_a_broken_one_is_skipped(text):
    assert bot_mod.tested_site(text, HOSTS) == "https://shop.example.com/"


def test_a_broken_test_run_does_not_spoil_the_finished_run(tmp_path, monkeypatch):
    bot, t, _ = make(tmp_path, monkeypatch, result=ConfigError("docker was not found"))
    send_and_run(bot, t, TEXT)
    assert any("не запустились: docker was not found" in x for x in t.texts()) and t.texts()[-1].startswith("Готово")


def test_the_list_of_hosts_is_checked(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TEST_HOSTS", "Shop.example.com, b.example.com")
    assert bot_mod.hosts_from_env() == {"shop.example.com", "b.example.com"}
    monkeypatch.setenv("TELEGRAM_TEST_HOSTS", "https://shop.example.com")
    with pytest.raises(ConfigError, match="host name"):
        bot_mod.hosts_from_env()


def test_tests_that_gave_no_result_are_not_shown_as_passed():
    data = {"counts": {}, "results": [], "timed_out": False, "url": "https://shop.example.com/", "exit_code": 137}
    counts = dict.fromkeys(("passed", "failed", "blocked", "missing-input", "draft", "skipped", "error"), 0)
    text = bot_results.tests_summary({**data, "counts": counts}, "en")
    assert "did not run" in text and "137" in text and "passed" not in text
