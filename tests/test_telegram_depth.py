"""The start buttons that end a run early."""

import json

import pytest

from test_telegram import FakeTelegram, make_bot, send_and_run

TEXT = {"text": "Users can log in with email and password. Site: https://shop.example.com"}


@pytest.mark.parametrize("button, files, last", [
    ("check", ["review.md"], "review"),
    ("cases", ["review.md", "tasks.md", "test-model.md"], "test-model"),
])
def test_a_short_run_ends_after_its_last_step(tmp_path, button, files, last):
    t = FakeTelegram()
    bot = make_bot(tmp_path, t)
    bot.test_hosts = frozenset({"shop.example.com"})
    session = send_and_run(bot, t, TEXT, button)
    session.thread.join(5)
    assert t.file_names() == files
    assert t.texts()[-1].startswith("Готово, выбранные шаги пройдены") and "Автотесты" not in t.texts()[-1]
    run = next(p for p in tmp_path.iterdir() if p.is_dir())
    meta = json.loads((run / "run.json").read_text("utf-8"))
    assert meta["status"] == "done" and meta["stopped_after"] == last
