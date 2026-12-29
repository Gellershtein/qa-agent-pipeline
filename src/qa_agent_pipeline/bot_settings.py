"""Settings of the Telegram bot: its environment variables, each checked at the start, and the rate limit of a chat.

Role: pure functions for `telegram_bot`; a wrong value raises ConfigError before the first message."""

from __future__ import annotations

import os
import re
import time
from collections import deque
from urllib.parse import urlparse

from .connectors.errors import ConfigError

MAX_PER_MINUTE = 20  # messages, commands and buttons served per chat in a minute when TELEGRAM_MAX_PER_MINUTE is unset
# Stops at brackets and quotes, so `[https://a.example](https://a.example)` gives two addresses, not one broken.
LINK = re.compile(r"https?://[^\s\[\]()<>\"'`]+")


class RateLimit:
    """Counts the updates of every chat in a sliding window of one minute."""

    def __init__(self, per_minute: int, clock=time.monotonic) -> None:
        if per_minute < 1:
            raise ConfigError("TELEGRAM_MAX_PER_MINUTE must be a whole number, 1 or more")
        self.per_minute, self.clock = per_minute, clock
        self.seen: dict[int, deque[float]] = {}
        self.warned: set[int] = set()

    def allow(self, chat_id: int) -> tuple[bool, bool]:
        """(serve this update, tell the chat about the limit). The chat is told once, then ignored until it slows down."""
        now = self.clock()
        times = self.seen.setdefault(chat_id, deque())
        while times and now - times[0] >= 60:
            times.popleft()
        if len(times) < self.per_minute:
            times.append(now)
            self.warned.discard(chat_id)
            return True, False
        first = chat_id not in self.warned
        self.warned.add(chat_id)
        return False, first


def limit_from_env() -> int:
    """TELEGRAM_MAX_PER_MINUTE, or the default when unset. Raises ConfigError for anything but a whole number."""
    value = os.environ.get("TELEGRAM_MAX_PER_MINUTE", "").strip()
    try:
        return int(value) if value else MAX_PER_MINUTE
    except ValueError:
        raise ConfigError("TELEGRAM_MAX_PER_MINUTE must be a whole number, 1 or more") from None


def publish_from_env() -> bool:
    """TELEGRAM_PUBLISH: `on` or `off` (default). Raises ConfigError for anything else."""
    value = os.environ.get("TELEGRAM_PUBLISH", "").strip().lower() or "off"
    if value not in ("on", "off"):
        raise ConfigError("TELEGRAM_PUBLISH must be on or off")
    return value == "on"


def hosts_from_env() -> frozenset[str]:
    """TELEGRAM_TEST_HOSTS: host names, comma-separated, on which the bot may run generated tests; empty = never."""
    hosts = frozenset(h.strip().lower() for h in os.environ.get("TELEGRAM_TEST_HOSTS", "").split(",") if h.strip())
    if bad := [h for h in hosts if not re.fullmatch(r"[a-z0-9.-]+", h)]:
        raise ConfigError(f"TELEGRAM_TEST_HOSTS: {bad[0]!r} is not a host name such as shop.example.com")
    return hosts


def people_from_env() -> tuple[set[int], frozenset[str]]:
    """TELEGRAM_ALLOWED_CHATS as (chat ids, user names in lower case without @)."""
    ids, names = set(), set()
    for item in os.environ.get("TELEGRAM_ALLOWED_CHATS", "").replace(",", " ").split():
        if re.fullmatch(r"-?\d+", item):
            ids.add(int(item))
        elif re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{3,31}", item):
            names.add(item[1:].lower())
        else:
            raise ConfigError(f"TELEGRAM_ALLOWED_CHATS: {item!r} is neither a chat id nor a user name such as @ivan_petrov")
    return ids, frozenset(names)


def owner_from_env() -> str:
    """TELEGRAM_OWNER: the user name of the owner without @; empty = guests get no button to write to them."""
    value = os.environ.get("TELEGRAM_OWNER", "").strip()
    if value and not re.fullmatch(r"@?[A-Za-z][A-Za-z0-9_]{3,31}", value):
        raise ConfigError(f"TELEGRAM_OWNER: {value!r} is not a user name such as @ivan_petrov")
    return value.removeprefix("@")


def tested_site(text: str, hosts: frozenset[str]) -> str:
    """The first https address in the requirements whose host the owner allowed, without its path; empty when there is none."""
    for url in LINK.findall(text):
        try:
            parts = urlparse(url.rstrip(".,;:"))
        except ValueError:  # not an address after all
            continue
        if parts.scheme == "https" and parts.netloc.lower() in hosts:
            return f"https://{parts.netloc.lower()}/"
    return ""
