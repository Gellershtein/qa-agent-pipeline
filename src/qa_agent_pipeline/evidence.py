"""Screenshots of what a run published: every Jira issue and Qase case it created, kept in the run folder as evidence.

Role: the step between `publish` and `cleanup`. The items of a test run are deleted sooner or later; the pictures and the
index with their hashes stay. A browser is needed because the pages are shown to a signed-in person only. The person signs in
once, by hand (`sign_in`); the session lives in a browser profile outside the project, and no password passes through this
program. `capture` only opens the pages of the keys in the receipt: it never clicks, types or sends a form. `capture_list` takes
one picture of the whole list; for Qase it selects the suite of the run, and it closes a product hint
that covers the rows; it clicks nothing else. Called by `cli` (`evidence`) and
`telegram_bot`; `cleanup` asks `missing_evidence` before it deletes anything.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

from .cleanup import keys_to_delete, read_receipt
from .connectors.errors import ConfigError
from .connectors.http import env, require_https
from .connectors.qase import TAG
from .publish import TARGETS

FOLDER = "evidence"
INDEX = "evidence.json"
QASE_APP = "https://app.qase.io"
PAGE_TIMEOUT = 30_000  # milliseconds to wait until the page shows the item
SETTLE = 1_500  # milliseconds for the rest of the page to appear after the key did
# The page is that of the item: its key stands in the tab title or in the text as a whole word (PROJ-1 is not PROJ-10), and
# the text has the mark that every published item carries. A sign-in page, a list or a deleted item has not both.
SHOWS_ITEM = """([key, tag]) => {
  const text = document.body ? document.body.innerText : "";
  return new RegExp("(^|[^A-Za-z0-9-])" + key + "(?![0-9])").test(document.title + "\\n" + text) && text.includes(tag);
}"""

LIST_MAX = 40  # rows that a picture of a list has to show; a longer list is cut by the page itself
SHOWS_LIST = """(keys) => {
  const text = document.body ? document.body.innerText : "";
  return keys.every((key) => new RegExp("(^|[^A-Za-z0-9-])" + key + "(?![0-9])").test(text));
}"""
_ONE_BROWSER = threading.RLock()  # Chrome opens a profile once; the bot takes pictures from two threads

# Opens one address and writes a picture of it; the page must be that of `key`. Returns the address the browser ended at.
Shot = Callable[[str, str, Path], str]


def profile_dir() -> Path:
    """Folder of the browser profile with the signed-in session: R2T_BROWSER_PROFILE, or a folder in the home directory."""
    return Path(os.environ.get("R2T_BROWSER_PROFILE", "").strip() or Path.home() / ".qa-agent-pipeline" / "browser").expanduser()


def signed_in() -> bool:
    """True when the sign-in window was used on this computer before; whether the session is still valid shows only on the page."""
    return (profile_dir() / "Default").is_dir()


def item_url(target: str, key: str) -> str:
    """Address of the page of one published item."""
    if target == "jira":
        return f"{require_https(env('JIRA_BASE_URL'), 'JIRA_BASE_URL').rstrip('/')}/browse/{key}"
    base = os.environ.get("QASE_APP_URL", "").strip() or QASE_APP
    return f"{require_https(base, 'QASE_APP_URL').rstrip('/')}/case/{key}"


def _prepare_profile() -> Path:
    """Create the profile folder; only its owner may read it, because the session in it opens the account without a password."""
    profile = profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    profile.chmod(0o700)
    return profile


@contextmanager
def _browser() -> Iterator:
    """The installed Chrome without a window, with the saved profile."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise ConfigError("screenshots need Playwright: pip install '.[browser]'") from None
    profile = _prepare_profile()
    with _ONE_BROWSER, sync_playwright() as pw:
        try:
            context = pw.chromium.launch_persistent_context(
                str(profile), channel="chrome", headless=True, viewport={"width": 1440, "height": 1500}, accept_downloads=False,
                ignore_default_args=["--use-mock-keychain", "--password-store=basic"],  # read the session Chrome saved at the sign-in
            )
        except Error as exc:
            raise ConfigError(f"Chrome did not start (is the sign-in window still open?): {str(exc).splitlines()[0]}") from None
        try:
            yield context
        finally:
            context.close()


def _chrome() -> str:
    """Path of the installed Chrome."""
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    found = next((p for name in ("google-chrome", "google-chrome-stable", "chrome") if (p := shutil.which(name))), None)
    if not found and Path(mac).is_file():
        found = mac
    if not found:
        raise ConfigError("Google Chrome was not found: it is needed for the sign-in")
    return found


def sign_in(targets: tuple[str, ...], run: Callable = subprocess.run) -> None:
    """Open the services in an ordinary Chrome window with the separate profile and wait until the person quits it.

    Nothing controls this window: identity providers refuse a sign-in in an automated browser, and a person should not type
    a password into one either."""
    pages = {"jira": item_url("jira", "").removesuffix("/browse/"), "qase": item_url("qase", "").removesuffix("/case/")}
    profile = _prepare_profile()
    run([_chrome(), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", *(pages[t] for t in targets)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


@contextmanager
def browser_shots() -> Iterator[Shot]:
    """The real `Shot`: a browser without a window that uses the saved session."""
    with _browser() as context:
        from playwright.sync_api import Error

        page = context.new_page()

        def shot(url: str, key: str, path: Path) -> str:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
                page.wait_for_function(SHOWS_ITEM, arg=[key, TAG], timeout=PAGE_TIMEOUT)
                page.wait_for_timeout(SETTLE)
                page.screenshot(path=str(path), full_page=True)
            except Error as exc:
                raise ConfigError(
                    f"{key}: the page did not show the item ({str(exc).splitlines()[0][:120]}). "
                    "Sign in with `qa-agent-pipeline evidence --sign-in` and try again"
                ) from None
            return page.url

        yield shot


def list_url(target: str, keys: list[str]) -> str:
    """Address of the page that lists the published items: a Jira search for the keys, or the Qase repository of the project."""
    if target == "jira":
        return f"{item_url('jira', '').removesuffix('/browse/')}/issues/?jql={quote(f'key in ({chr(44).join(keys)}) ORDER BY key ASC')}"
    return f"{item_url('qase', '').removesuffix('/case/')}/project/{keys[0].rsplit('-', 1)[0]}"


def _list_shot(url: str, keys: list[str], suite: str, path: Path) -> str:
    """Take a picture of a list that shows every key of `keys`; `suite` is the Qase suite to select first."""
    with _browser() as context:
        from playwright.sync_api import Error

        page = context.new_page()
        page.set_viewport_size({"width": 1280, "height": 320 + 42 * len(keys)})
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
            if suite:
                page.get_by_text(suite, exact=True).first.click(timeout=PAGE_TIMEOUT)
            page.wait_for_function(SHOWS_LIST, arg=keys, timeout=PAGE_TIMEOUT)
            page.wait_for_timeout(SETTLE)
            hint = page.get_by_role("button", name="Got it", exact=True)
            if hint.count():  # a product hint of Jira covers the rows
                hint.first.click(timeout=PAGE_TIMEOUT)
                page.wait_for_timeout(SETTLE // 3)
            page.screenshot(path=str(path))
        except Error as exc:
            raise ConfigError(
                f"the list with {keys[0]} did not appear ({str(exc).splitlines()[0][:120]}). "
                "Sign in with `qa-agent-pipeline evidence --sign-in` and try again"
            ) from None
        return page.url


def capture_list(run_dir: str | Path, target: str, shot: Callable[[str, list[str], str, Path], str] = _list_shot) -> Path:
    """One picture of all items the run created in `target`: `evidence/<target>-list.png`. The first `LIST_MAX` rows must be on it.

    It shows a person the result of a step at once. `cleanup` still wants the picture of every single item."""
    run = Path(run_dir)
    receipt = read_receipt(run)
    keys = keys_to_delete(receipt, target)[:LIST_MAX]
    if not keys:
        raise ConfigError(f"nothing was published to {target} from this run")
    url = list_url(target, keys)
    path = run / FOLDER / f"{target}-list.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    landed = shot(url, keys, receipt[target].get("suite") or f"{TAG} {run.name}" if target == "qase" else "", path)
    if urlparse(landed).hostname != urlparse(url).hostname:
        path.unlink(missing_ok=True)
        raise ConfigError(f"the browser ended at {urlparse(landed).hostname}, sign in with `qa-agent-pipeline evidence --sign-in`")
    return path


def _index(run: Path) -> dict:
    """Contents of the evidence index of a run; empty when nothing was captured yet."""
    path = run / FOLDER / INDEX
    try:
        data = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    return data if isinstance(data, dict) else {}


def missing_evidence(run: Path, plan: dict[str, list[str]]) -> list[str]:
    """Items of `plan` (target -> keys) without an intact picture: never captured, deleted, or changed since."""
    index = _index(run)
    lacking = []
    for target, keys in plan.items():
        for key in keys:
            entry = index.get(target, {}).get(key, {})
            path = run / FOLDER / target / f"{key}.png"
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry.get("sha256"):
                lacking.append(f"{target} {key}")
    return lacking


def capture(run_dir: str | Path, targets: tuple[str, ...] = TARGETS, shots: Callable = browser_shots) -> dict[str, list[str]]:
    """Take a picture of every item the run created and has not deleted; returns the captured keys per target.

    Items with an intact picture are skipped, so an interrupted command continues where it stopped. The index is written after
    every picture. A page of another host (a sign-in page) is an error, not evidence."""
    run = Path(run_dir)
    receipt = read_receipt(run)
    plan = {t: keys_to_delete(receipt, t) for t in TARGETS if t in targets}
    todo = [tuple(item.split(" ", 1)) for item in missing_evidence(run, plan)]
    done: dict[str, list[str]] = {}
    if not todo:
        return done
    index = _index(run)
    with shots() as shot:
        for target, key in todo:
            url = item_url(target, key)
            path = run / FOLDER / target / f"{key}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            landed = shot(url, key, path)
            if urlparse(landed).hostname != urlparse(url).hostname:
                path.unlink(missing_ok=True)
                raise ConfigError(f"{key}: the browser ended at {urlparse(landed).hostname}, sign in with `qa-agent-pipeline evidence --sign-in`")
            index.setdefault(target, {})[key] = {
                "url": url, "file": f"{target}/{key}.png", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            (run / FOLDER / INDEX).write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
            done.setdefault(target, []).append(key)
    (run / FOLDER / "README.md").write_text(render(index), encoding="utf-8")
    return done


def render(index: dict) -> str:
    """Markdown page with all pictures, for a person."""
    lines = ["# What this run published", "", "Pictures of the pages, taken after publishing. The items may have been deleted since."]
    for target, items in index.items():
        lines += ["", f"## {target.capitalize()}: {len(items)}"]
        for key, entry in items.items():
            lines += ["", f"### {key}", f"{entry['url']}, {entry['at']}", "", f"![{key}]({entry['file']})"]
    return "\n".join(lines) + "\n"
