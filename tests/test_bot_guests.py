"""People who are not on the allow-list read the pages about the project and reach nothing else."""
import json

import pytest

from qa_agent_pipeline.bot_about import document, pages
from qa_agent_pipeline.bot_texts import CHOOSE, KEYS, TEXTS
from qa_agent_pipeline.connectors.errors import ConfigError
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.telegram_bot import GUEST_COMMANDS, GUEST_PER_MINUTE, GUESTS_PER_MINUTE, Bot, TelegramApi
from test_telegram import FakeTelegram

GUEST = 419900000


class NoModel(FakeProvider):
    def complete(self, *args, **kwargs):
        raise AssertionError("a guest reached the model")


@pytest.fixture
def world(tmp_path):
    t = FakeTelegram()
    return Bot(TelegramApi("TOKEN", t), NoModel(), {1}, tmp_path, languages={1: "ru"}), t


def write(bot, chat=GUEST, kind="private", **message):
    bot.handle({"message": {"chat": {"id": chat, "type": kind}, **message}})


def press(bot, data, chat=GUEST):
    bot.handle({"callback_query": {"id": "Q", "data": data, "message": {"message_id": 5, "chat": {"id": chat, "type": "private"}}}})


def shown(t):
    """The text and the callback data of the last message that was edited."""
    last = json.loads(t.sent("editMessageText")[-1])
    return last["text"], [b["callback_data"] for row in last["reply_markup"]["inline_keyboard"] for b in row]


def keys(t):
    """The labels of the last keyboard under the input field."""
    marks = [json.loads(b).get("reply_markup", {}) for b in t.sent("sendMessage")]
    return [key["text"] for row in [m for m in marks if "keyboard" in m][-1]["keyboard"] for key in row]


def test_a_guest_chooses_a_language_and_reads_the_pages(world):
    bot, t = world
    write(bot, text="/start")
    assert t.texts() == [CHOOSE]
    press(bot, "lang:en")
    text = t.texts()[-1]
    assert "allow-list" in text and str(GUEST) in text and keys(t) == ["📚 About the project", "🌐 Language"]
    write(bot, text="📚 About the project")
    assert t.texts()[-1].startswith("📚 About the project") and len(t.buttons()) == 1
    press(bot, "about:en:2")
    text, buttons = shown(t)
    assert text.startswith(pages("en")[2][0]) and buttons == ["about:en:1", "about:en", "about:en:3"]
    press(bot, "about:en:all")
    assert t.file_names() == ["about.md"]


@pytest.mark.parametrize("message", [
    {"text": "Users can log in with email and password."}, {"text": "/example"}, {"text": "/status"}, {"text": "/cancel"},
    {"document": {"file_name": "r.md", "file_id": "x", "file_size": 10}, "caption": "run it"},
])
def test_a_guest_cannot_start_or_store_anything(world, tmp_path, message):
    bot, t = world
    write(bot, **message)
    for data in ("all:1", "pub:1", "steps:1", "example", "cancel:1", "retry:1:2", "fix", "stop", "about:xx", "about:ru:99", "about:ru:-1", "about:ru:²", "lang:xx"):
        press(bot, data)
    assert bot.sessions == {} and bot.held == {} and bot.languages == {1: "ru"} and list(tmp_path.iterdir()) == []
    assert not t.sent("sendDocument") and not t.sent("getFile") and set(t.texts()) == {CHOOSE}


def test_a_flood_of_a_guest_is_ignored_and_does_not_touch_the_allowed_chats(world):
    bot, t = world
    for _ in range(GUEST_PER_MINUTE + 30):
        write(bot, text="hello")
    assert len(t.texts()) == GUEST_PER_MINUTE
    for chat in range(1000, 1000 + 2000):
        write(bot, chat=chat, text="hello")
    assert len(t.texts()) == GUESTS_PER_MINUTE and len(bot.guest_limit.seen) <= 1001
    write(bot, chat=1, text="/status")
    assert "ничего не запущено" in t.texts()[-1]


def test_groups_get_no_answer(world):
    bot, t = world
    write(bot, kind="group", text="/start")
    assert t.calls == []


def test_an_allowed_chat_reads_the_pages_without_losing_the_greeting(world):
    bot, t = world
    write(bot, chat=1, text="/start")
    assert keys(t) == ["📄 Пример", "📊 Статус", "📚 О проекте", "🌐 Язык", "✖️ Отменить прогон", "❓ Помощь"]
    write(bot, chat=1, text="📚 О проекте")
    assert t.texts()[-1].startswith("📚 О проекте") and not t.sent("editMessageText")
    press(bot, "about:ru:0", chat=1)
    assert shown(t)[0].startswith(pages("ru")[0][0])
    write(bot, chat=1, text="/about")
    assert t.texts()[-1].startswith("📚 О проекте")


def test_every_key_is_a_command_in_both_languages_and_never_requirements(tmp_path):
    for language in ("ru", "en"):
        t = FakeTelegram()
        bot = Bot(TelegramApi("TOKEN", t), NoModel(), {1}, tmp_path, languages={1: "ru"})
        write(bot, chat=1, text="Users can log in with email and password.")
        for label, command in KEYS.items():
            if label == TEXTS[language][f"key.{command[1:]}"] and command not in ("/cancel", "/example"):
                write(bot, chat=1, text=label)
        assert len(bot.sessions[1].parts) == 1
        write(bot, chat=1, text=TEXTS[language]["key.cancel"])
        assert bot.sessions == {}
    assert len(KEYS) == 12


def test_guests_see_a_short_menu_and_allowed_chats_the_full_one(world):
    bot, t = world
    bot.prepare()
    menus = [json.loads(b) for b in t.sent("setMyCommands")]
    assert [c["command"] for c in menus[0]["commands"]] == list(GUEST_COMMANDS)
    assert menus[-1]["scope"] == {"type": "chat", "chat_id": 1} and len(menus[-1]["commands"]) > len(GUEST_COMMANDS)


def test_the_pages_are_complete_in_both_languages_and_fit_a_message():
    assert len(pages("ru")) == len(pages("en")) == 9
    for language in ("ru", "en"):
        for title, text in pages(language):
            assert title and text and len(title) < 60 and len(title) + len(text) < 3500
        assert document(language).count("\n## ") == 9


def test_a_guest_can_write_to_the_owner(tmp_path):
    for language, label in (("ru", "✉️ Написать владельцу"), ("en", "✉️ Write to the owner")):
        t = FakeTelegram()
        write(Bot(TelegramApi("TOKEN", t), NoModel(), {1}, tmp_path, owner="ivan_petrov"), text="/start")
        press(Bot(TelegramApi("TOKEN", t), NoModel(), {1}, tmp_path, owner="ivan_petrov"), f"lang:{language}")
        greeting, last = (json.loads(b) for b in t.sent("sendMessage")[-2:])
        assert "keyboard" in greeting["reply_markup"]
        assert last["reply_markup"] == {"inline_keyboard": [[{"text": label, "url": "https://t.me/ivan_petrov"}]]}


def test_without_an_owner_a_guest_gets_only_the_greeting(world):
    bot, t = world
    write(bot, text="/start")
    press(bot, "lang:ru")
    assert len(t.texts()) == 2 and "t.me" not in str(t.calls)


def test_the_owner_is_a_user_name(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN")
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "1")
    for value, owner in (("", ""), ("@Ivan_Petrov", "Ivan_Petrov"), (" ivan_petrov ", "ivan_petrov")):
        monkeypatch.setenv("TELEGRAM_OWNER", value)
        assert Bot.from_env(NoModel(), FakeTelegram()).owner == owner
    for wrong in ("https://t.me/ivan", "@iv", "ivan petrov", "15"):
        monkeypatch.setenv("TELEGRAM_OWNER", wrong)
        with pytest.raises(ConfigError, match="TELEGRAM_OWNER"):
            Bot.from_env(NoModel(), FakeTelegram())


@pytest.mark.parametrize("owner", ["", "ivan_petrov"])
def test_requirements_of_a_guest_get_one_short_answer_and_no_second_greeting(tmp_path, owner):
    t = FakeTelegram()
    bot = Bot(TelegramApi("TOKEN", t), NoModel(), {1}, tmp_path, owner=owner)
    write(bot, text="/start")
    press(bot, "lang:en")
    for message in ({"text": "Users can log in with email and password."}, {"document": {"file_name": "r.md", "file_id": "x", "file_size": 10}}):
        before = len(t.texts())
        write(bot, **message)
        assert len(t.texts()) == before + 1 and t.texts()[-1].startswith("No run was started") and str(GUEST) in t.texts()[-1]
        assert ("https://t.me/ivan_petrov" in t.sent("sendMessage")[-1].decode()) == bool(owner)
    assert not t.sent("getFile") and bot.sessions == {} and list(tmp_path.iterdir()) == []
    write(bot, text="/start")
    assert t.texts().count(CHOOSE) == 1 and any(x.startswith("👋 Hi!") for x in t.texts()[-2:])
    write(bot, text="/about")
    assert t.texts()[-1].startswith("📚 About the project")
    write(bot, text="🌐 Language")
    assert t.texts()[-1] == CHOOSE
