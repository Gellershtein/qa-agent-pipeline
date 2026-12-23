"""The browser behind `qa-agent-pipeline run-tests --url`: carries out the actions that generated tests ask for.

Role: the trusted half of a test run. The generated code stays in a container without a network and can only send the names
of `ACTIONS` with plain values, one JSON line each; this module does them in a browser on the host and answers. The browser
is a fresh one, without the profile or the sign-ins of the person, and it resolves only the host of the tested address, so a
test (or a redirect of the site) cannot reach anything else. Every test gets an empty session and a picture of its last page.
Called by `testrun`."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO
from urllib.parse import urljoin, urlparse

from .connectors.errors import ConfigError

# What a test may ask for: action -> number of arguments. `begin` and `end` are sent by the `app` fixture around a test.
ACTIONS = {
    "goto": 1, "fill": 2, "click": 1, "select": 2, "text": 1, "texts": 1, "value": 1, "attributes": 2,
    "count": 1, "exists": 1, "is_enabled": 1, "path": 0,
}
STEP_TIMEOUT = 5_000  # milliseconds to wait for an element
SETTLE = 200  # milliseconds after a click, for pages that change without a load
MAX_LINE = 20_000  # characters of one request
MAX_VALUE = 5_000  # characters of one text that goes back to a test
_NAME = re.compile(r"[\w-]+")
_TEST = re.compile(r"test_[a-z0-9_]{1,150}")


class StepError(Exception):
    """An action could not be done; the text goes back to the test."""


def check_url(url: str) -> str:
    """The address of the tested site. Raises ConfigError unless it is http(s) with a host and without credentials."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not re.fullmatch(r"[A-Za-z0-9.-]+", parts.hostname or "") or "@" in parts.netloc:
        raise ConfigError(f"{url!r} is not an address like https://shop.example.com")
    return url


def selector(name: str) -> str:
    """CSS for an element name: a plain word is looked up in the usual test attributes, in `id` and in `name`; the rest is CSS."""
    if _NAME.fullmatch(name):
        return ", ".join([*(f'[{a}="{name}"]' for a in ("data-test", "data-testid", "data-qa", "id", "name"))])
    return name


class Session:
    """The pages of one test run: one fresh browser context per test."""

    def __init__(self, browser, url: str, shots: Path) -> None:
        self.browser, self.url, self.shots = browser, url, shots
        self.context = self.page = None
        self.test = ""

    def begin(self, test: str) -> None:
        """Open an empty session for a test."""
        self.end()
        if not _TEST.fullmatch(test):
            raise StepError("bad test name")
        self.context = self.browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=False)
        self.context.set_default_timeout(STEP_TIMEOUT)
        self.page, self.test = self.context.new_page(), test

    def end(self) -> None:
        """Keep a picture of the last page and close the session."""
        if self.context is None:
            return
        try:
            if self.page.url != "about:blank":
                self.page.screenshot(path=str(self.shots / f"{self.test}.png"))
        finally:
            self.context.close()
            self.context = self.page = None

    def do(self, action: str, args: list):
        """Carry out one action and return a plain value."""
        if ACTIONS.get(action) != len(args) or not all(isinstance(a, str) for a in args):
            raise StepError("unknown action or wrong arguments (all of them are strings)")
        if self.page is None:
            raise StepError("no test is running")
        if action == "path":
            return urlparse(self.page.url).path
        if action == "goto":
            target = urljoin(self.url, args[0])
            if urlparse(target).hostname != urlparse(self.url).hostname or urlparse(target).scheme not in ("http", "https"):
                raise StepError("only pages of the tested site can be opened")
            self.page.goto(target, wait_until="load", timeout=4 * STEP_TIMEOUT)
            return None
        found = self.page.locator(selector(args[0]))
        if action == "count":
            return found.count()
        if action == "exists":
            return found.count() > 0 and found.first.is_visible()
        if action in ("texts", "attributes"):
            if found.count() == 0:
                return []
            items = found.all_inner_texts() if action == "texts" else found.evaluate_all("(els, a) => els.map(e => e.getAttribute(a) || '')", args[1])
            return [str(item).strip()[:MAX_VALUE] for item in items]
        element = found.first
        if action == "text":
            return element.inner_text().strip()[:MAX_VALUE]
        if action == "value":
            return element.input_value()[:MAX_VALUE]
        if action == "is_enabled":
            return element.is_enabled()
        if action == "fill":
            element.fill(args[1])
        elif action == "select":
            element.select_option(args[1])
        else:
            element.click()
        self.page.wait_for_timeout(SETTLE)
        return None


@contextmanager
def open_session(url: str, shots: Path) -> Iterator[Session]:
    """A headless Chrome that can resolve only the host of `url`."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise ConfigError("tests in a browser need Playwright: pip install '.[browser]'") from None
    host = urlparse(check_url(url)).hostname
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", args=[f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE {host}"])
        except Error as exc:
            raise ConfigError(f"Chrome did not start: {str(exc).splitlines()[0]}") from None
        try:
            session = Session(browser, url, shots)
            yield session
            session.end()
        finally:
            browser.close()


def answer(session, line: str) -> dict:
    """Do what one request line asks and return the reply: `{"ok": value}` or `{"error": text}`. Never raises for a bad request."""
    try:
        request = json.loads(line)
        action, args = request["do"], request["args"]
        if action == "begin":
            return {"ok": session.begin(str(args[0]))}
        if action == "end":
            return {"ok": session.end()}
        return {"ok": session.do(action, args)}
    except StepError as exc:
        return {"error": str(exc)}
    except (ValueError, KeyError, IndexError, TypeError):
        return {"error": "bad request"}
    except Exception as exc:  # an error of the browser: the element did not appear, the page did not load
        first = (str(exc).splitlines() or [""])[0]
        return {"error": "the element did not appear or could not be used in time" if "Timeout" in first else first[:200]}


def serve(session, requests: IO[str], replies: IO[str]) -> None:
    """Answer requests until the other side closes the channel."""
    while line := requests.readline(MAX_LINE):
        if not line.endswith("\n"):
            return  # a request that long is not ours
        try:
            replies.write(json.dumps(answer(session, line)) + "\n")
            replies.flush()
        except (BrokenPipeError, OSError):
            return
