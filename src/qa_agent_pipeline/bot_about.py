"""The pages about the project that anybody can read in the Telegram bot.

Role: loads `about/<language>/<n>-<name>.md` for `telegram_bot`. The first line of a file is its title. Reading a page needs no
model and no state: the button of a page carries its language and number."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=None)
def pages(language: str) -> tuple[tuple[str, str], ...]:
    """(title, text) of every page in the order of the file names."""
    folder = resources.files("qa_agent_pipeline").joinpath(f"about/{language}")
    found = []
    for item in sorted((f for f in folder.iterdir() if f.name.endswith(".md")), key=lambda f: f.name):
        title, _, text = item.read_text("utf-8").partition("\n")
        found.append((title.strip(), text.strip()))
    return tuple(found)


def document(language: str) -> str:
    """All pages as one Markdown document."""
    return "# qa-agent-pipeline\n\n" + "\n\n".join(f"## {title}\n\n{text.replace(chr(10) + '• ', chr(10) + '- ')}" for title, text in pages(language)) + "\n"
