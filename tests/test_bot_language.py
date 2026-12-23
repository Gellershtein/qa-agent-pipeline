"""A chat chooses its language first; the messages, the captions, the headings of the files and the agents follow it."""
import json
import re
import string

import pytest

from qa_agent_pipeline.agents import AGENTS, in_language
from qa_agent_pipeline.autotests import render_missing
from qa_agent_pipeline.bot_texts import CHOOSE, EN, LINES, RU, localized, numbers
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider
from qa_agent_pipeline.telegram_bot import COMMANDS, Bot, TelegramApi
from qa_agent_pipeline.testrun import render
from test_telegram import FakeTelegram, finish, press

TEXT = "Users can log in with email and password."
CYRILLIC = re.compile("[\u0400-\u04ff]")


class Recorder(FakeProvider):
    """Remembers the system prompts."""

    def __init__(self):
        super().__init__()
        self.systems = []

    def complete(self, system, prompt, **k):
        self.systems.append(system)
        return super().complete(system, prompt, **k)


def make(tmp_path, languages=None):
    t, model = FakeTelegram(), Recorder()
    return Bot(TelegramApi("TOKEN", t), model, {1}, tmp_path, languages=languages), t, model


def write(bot, text):
    bot.handle({"message": {"chat": {"id": 1}, "text": text}})


def test_both_languages_have_the_same_texts_and_placeholders():
    def fields(text):
        return {name for _, name, _, _ in string.Formatter().parse(text) if name}

    assert set(RU) == set(EN)
    for key in RU:
        if key != "example":
            assert fields(RU[key]) == fields(EN[key]), key
    assert not [key for key, text in EN.items() if CYRILLIC.search(text) and key != "cmd.language"]
    assert {f"cmd.{c}" for c in COMMANDS} <= set(RU) and {f"step.{a.id}" for a in AGENTS} | {f"note.{a.id}" for a in AGENTS} <= set(RU)


def test_the_first_message_waits_for_the_choice(tmp_path):
    bot, t, _ = make(tmp_path)
    write(bot, TEXT)
    assert t.texts() == [CHOOSE] and bot.sessions == {}
    press(bot, "lang:en")
    assert t.texts()[-1].startswith("Received: message") and bot.sessions[1].requirements == TEXT


@pytest.mark.parametrize("first, answer", [("/start", "Hi!"), ("hello", "Hi!"), ("/status", "Nothing is running")])
def test_after_the_choice_the_bot_answers_what_was_sent(tmp_path, first, answer):
    bot, t, _ = make(tmp_path)
    write(bot, first)
    press(bot, "lang:en")
    assert answer in t.texts()[-1]


def test_the_choice_survives_a_restart_and_a_broken_file_only_asks_again(tmp_path):
    bot, t, _ = make(tmp_path)
    write(bot, "/start")
    press(bot, "lang:en")
    bot, t, _ = make(tmp_path)
    write(bot, "/help")
    assert t.texts()[0].startswith("Send the requirements")
    for broken in ("[]", "{", '{"x": "en"}', '{"1": "xx"}'):
        (tmp_path / "bot-languages.json").write_text(broken)
        assert make(tmp_path)[0].languages == {}


def test_an_unknown_language_and_an_old_button_change_nothing(tmp_path):
    bot, t, _ = make(tmp_path)
    press(bot, "lang:xx")
    press(bot, "all:abc")
    assert bot.languages == {} and set(t.texts()) == {CHOOSE}


@pytest.mark.parametrize("language, name", [("en", "English"), ("ru", "Russian")])
def test_a_run_speaks_the_language_of_the_chat(tmp_path, language, name):
    bot, t, model = make(tmp_path, {1: language})
    write(bot, TEXT)
    press(bot, t.buttons()["all"])
    finish(bot)
    agents = [s for s in model.systems if "Write in" in s]
    assert len(agents) == 6 and all(f"Write in {name}, also when" in s for s in agents)
    captions = b"".join(d for d in t.sent("sendDocument") if b"autotests.zip" not in d).decode("utf-8", "replace")
    if language == "en":
        assert not CYRILLIC.search("".join(t.texts()) + captions)
    else:
        assert "## Замечания" in captions and "## Findings" not in captions
    run = next(tmp_path.glob("*-telegram"))
    assert "## Findings" in (run / "review.md").read_text() and json.loads((run / "run.json").read_text())["language"] == language


def test_changing_the_language_renews_the_open_menu(tmp_path):
    bot, t, _ = make(tmp_path, {1: "ru"})
    write(bot, TEXT)
    write(bot, "/language")
    press(bot, "lang:en")
    assert t.texts()[-1].startswith("Received: message") and bot.sessions[1].language == "en"


def test_agents_follow_the_requirements_without_a_choice(tmp_path):
    prompt = AGENTS[0].system_prompt()
    assert in_language(prompt, "") == prompt
    for agent in AGENTS:
        assert "in the language of the requirements" not in in_language(agent.system_prompt(), "ru")
    with pytest.raises(ValueError, match="unknown language"):
        run_pipeline(TEXT, FakeProvider(), tmp_path, language="xx")


def test_only_fixed_lines_are_translated():
    code = "## Findings\nThe Findings are few.\n```python\n## Findings\n```"
    assert localized("ru", code) == "## Замечания\nThe Findings are few.\n```python\n## Findings\n```"
    assert localized("en", code) == code
    assert numbers("ru", "3 (blocker 0, major 3, minor 0)") == "3 (блокеров 0, серьёзных 3, мелких 0)" and numbers("ru", "2 of 5") == "2 из 5"


def test_every_translated_line_still_exists_in_the_program():
    counts = {k: 1 for k in ("passed", "failed", "blocked", "error", "draft", "missing-input", "skipped")}
    data = {"counts": counts, "image": "x", "timed_out": False, "results": [], "url": "https://example.com"}
    written = "\n".join([render_missing([("password", "TC-1")]), render(data), "Counted by the program from the artifacts.", "| Item | Count |"])
    assert [line for line in LINES if line not in written] == []
