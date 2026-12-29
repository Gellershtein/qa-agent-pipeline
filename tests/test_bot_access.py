"""The allow-list with user names, and the values for signing in that a person gives in the chat."""
import json

import pytest

from qa_agent_pipeline import bot_results
from qa_agent_pipeline.connectors import ConfigError
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.telegram_bot import Bot, TelegramApi
from qa_agent_pipeline.testrun import credentials_needed
from test_telegram import FakeTelegram, press, wait_until

COUNTS = {"passed": 1, "failed": 0, "blocked": 0, "draft": 0, "missing-input": 0, "skipped": 0, "error": 0}
TEXT = "Site: https://shop.example.com/start. Users can log in with email and password."
SECRET = "Pa55-word-for-tests"


def people(tmp_path, names=("ivan_petrov",), ids=()):
    t = FakeTelegram()
    return Bot(TelegramApi("TOKEN", t), FakeProvider(), set(ids), tmp_path, allowed_names=frozenset(names)), t


def write(bot, chat, name="", text="/start", kind="private"):
    bot.handle({"message": {"message_id": 77, "chat": {"id": chat, "type": kind, "username": name}, "text": text}})


def test_a_listed_name_opens_the_bot_once_and_then_the_chat_counts(tmp_path):
    bot, t = people(tmp_path)
    write(bot, 10, "Ivan_Petrov")
    assert bot.allowed == {10}
    write(bot, 20, "ivan_petrov")  # somebody else has taken the name
    assert bot.allowed == {10}
    write(bot, 10, "new_name")
    assert bot.held[10][0]["text"] == "/start" and 20 not in bot.held
    again, _ = people(tmp_path)
    assert again.allowed == {10}
    removed, _ = people(tmp_path, names=("anna_s",))
    assert removed.allowed == set()


def test_other_names_and_groups_stay_guests(tmp_path):
    bot, t = people(tmp_path)
    write(bot, 10, "ivan_petrov2")
    write(bot, 11, "")
    write(bot, -12, "ivan_petrov", kind="supergroup")
    assert bot.allowed == set() and list(tmp_path.iterdir()) == []


def test_a_broken_file_of_people_opens_nothing(tmp_path):
    for broken in ("[]", "{", '{"ivan_petrov": "10"}', '{"other": 10}', '{"ivan_petrov": true}'):
        (tmp_path / "bot-people.json").write_text(broken)
        assert people(tmp_path)[0].allowed == set()


def test_the_list_takes_ids_and_names(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "15, @Ivan_Petrov,-100")
    bot = Bot.from_env(FakeProvider(), FakeTelegram())
    assert bot.allowed == {15, -100} and bot.names == {"ivan_petrov"}
    for wrong in ("ivan_petrov", "@iv", "https://t.me/ivan", ""):
        monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", wrong)
        with pytest.raises(ConfigError):
            Bot.from_env(FakeProvider(), FakeTelegram())


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A run that has reached the question; `calls` holds the settings the tests were started with."""
    calls = []

    def run_tests(run_dir, **kwargs):
        calls.append(kwargs["settings"])
        (run_dir / "test-run.md").write_text("# Test run\n")
        return {"counts": COUNTS, "results": [], "timed_out": False, "url": kwargs["url"]}

    monkeypatch.setattr(bot_results, "run_tests", run_tests)
    monkeypatch.setattr(bot_results, "credentials_needed", lambda run_dir: ("username", "password"))
    t = FakeTelegram()
    bot = Bot(TelegramApi("TOKEN", t), FakeProvider(), {1}, tmp_path, test_hosts=frozenset({"shop.example.com"}), languages={1: "en"})

    def start():
        write(bot, 1, text=TEXT)
        session = bot.sessions[1]
        press(bot, t.buttons()["all"])
        wait_until(lambda: "nologin" in t.buttons())
        return session

    return bot, t, calls, start


def test_the_values_go_to_the_tests_only_and_the_message_is_deleted(run, tmp_path, capsys):
    bot, t, calls, start = run
    session = start()
    write(bot, 1, text=f"tester_one\n{SECRET}")
    session.thread.join(5)
    assert calls == [{"username": "tester_one", "password": SECRET}]
    assert {"chat_id": 1, "message_id": 77} in [json.loads(b) for b in t.sent("deleteMessage")]
    sent = b"".join(b for _, b in t.calls if b)
    saved = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    assert SECRET.encode() not in sent + saved and SECRET not in capsys.readouterr().out + repr(session)
    assert session.login == () and session.login_answer.empty()


def test_a_wrong_answer_is_asked_again_and_a_command_still_works(run):
    bot, t, calls, start = run
    session = start()
    write(bot, 1, text="only-one-line")
    assert "Lines needed: 2" in t.texts()[-1]
    write(bot, 1, text="tester\nabc")
    assert "Lines needed: 2" in t.texts()[-1] and calls == []
    write(bot, 1, text="/status")
    assert t.texts()[-1].startswith("Run")
    write(bot, 1, text=f"tester\n{SECRET}")
    session.thread.join(5)
    assert len(calls) == 1


def test_without_signing_in_and_without_an_answer_the_tests_still_run(run):
    bot, t, calls, start = run
    session = start()
    press(bot, t.buttons()["nologin"])
    session.thread.join(5)
    bot.login_timeout = 0.05
    write(bot, 1, text=TEXT)
    session = bot.sessions[1]
    press(bot, t.buttons()["all"])
    session.thread.join(5)
    assert calls == [{}, {}]


def test_a_cancel_ends_the_wait_and_starts_no_tests(run):
    bot, t, calls, start = run
    session = start()
    write(bot, 1, text="/cancel")
    session.thread.join(5)
    assert not session.thread.is_alive() and calls == []


def test_an_error_of_the_tests_does_not_show_the_values(run, monkeypatch, capsys):
    bot, t, _, start = run

    def broken(run_dir, **kwargs):
        raise RuntimeError(f"docker run -e X={kwargs['settings']['password']}")

    monkeypatch.setattr(bot_results, "run_tests", broken)
    session = start()
    write(bot, 1, text=f"tester\n{SECRET}")
    session.thread.join(5)
    assert SECRET not in "".join(t.texts()) + capsys.readouterr().out


def test_only_names_for_signing_in_are_asked_for(tmp_path):
    folder = tmp_path / "autotests" / "tests"
    folder.mkdir(parents=True)
    (folder / "test_tc_1_a.py").write_text('app.setting("password")\napp.setting("price_selector")\napp.click("login")')
    assert credentials_needed(tmp_path) == ("password",)
    (folder / "test_tc_2_b.py").write_text('for name in ("username", "locked_password", "title"):\n    app.setting(name)')
    assert credentials_needed(tmp_path) == ("username", "locked_password", "password")
    assert credentials_needed(tmp_path / "nothing") == ()


@pytest.mark.parametrize("end", ["silence", "button"])
def test_values_that_come_too_late_are_deleted_and_never_become_requirements(run, tmp_path, end):
    bot, t, calls, start = run
    if end == "silence":
        bot.login_timeout = 0.05
    session = start()
    if end == "button":
        press(bot, t.buttons()["nologin"])
    session.thread.join(5)
    deleted = len(t.sent("deleteMessage"))
    bot.handle({"message": {"message_id": 77, "chat": {"id": 1, "type": "private"}, "text": "standard_user\nlate-password-1"}})
    assert len(t.sent("deleteMessage")) == deleted + 1 and b"77" in t.sent("deleteMessage")[-1]
    assert "no longer waited" in t.texts()[-1] and 1 not in bot.sessions and calls == [{}]
    write(bot, 1, text="The user signs in with email and password.\nAfter five wrong attempts the account is locked.")
    assert 1 in bot.sessions  # two lines of real requirements are not mistaken for the values


def test_links_after_an_unanswered_question_are_not_deleted(run):
    bot, t, calls, start = run
    bot.login_timeout = 0.05
    start().thread.join(5)
    assert not bot._is_late_login(1, "https://a.example.com/page\nhttps://b.example.com/page")
    bot.late_logins[1] = (2, 0.0)
    assert not bot._is_late_login(1, "standard_user\nlate-password-1")  # an hour later nothing is guessed
