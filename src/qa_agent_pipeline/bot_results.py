"""What happens to the results of a run: files in the chat, items in Jira and Qase, pictures of them, tests in a browser.

Role: the part of the bot between the pipeline and the connectors. Publishing and tests need the permission of the owner of the bot."""

from __future__ import annotations

import io
import queue
import re
import threading
import time
import zipfile
from pathlib import Path

from .agents import AgentSpec
from .autotests import MISSING_FILE
from .bot_chat import Chat
from .bot_session import PUBLISH_STEPS, Session, step_caption, step_name
from .bot_texts import tr
from .connectors.errors import ApiError, ConfigError, NothingCreated
from .connectors.http import redact
from .counts import count_rows
from .evidence import FOLDER, capture, capture_list, signed_in
from .pii import mask_pii
from .providers import ProviderError
from .publish import publish_run
from .testrun import SHOTS, credentials_needed, executed, run_tests

# How long after an unanswered question the values for signing in are still recognised and deleted (seconds).
LATE_LOGIN = 3600
TEST_TIMEOUT = 600  # seconds for all tests of a run
MAX_TEST_PHOTOS = 3  # pictures of failed tests that go to the chat; the rest stays in the run folder
DETAILS_WAIT = 240  # seconds the end of a run waits for the pictures of the single items
MAX_ARCHIVE = 45_000_000  # bytes; Telegram accepts files up to 50 MB from a bot


class Results(Chat):
    """Delivers and publishes the results of a run. A failure is reported in the chat and never stops the run."""

    lock: threading.Lock
    publish: bool  # the owner allows the chats to create items in Jira and Qase
    finished: dict[int, Session]  # chat id -> its last run when its results were not published
    late_logins: dict[int, tuple[int, float]]
    login_timeout: float

    def send_step(self, session: Session, spec: AgentSpec, path: Path) -> None:
        """Send the result of one step with a caption that explains it. The autotests go as an archive.

        A failed upload is reported and the run goes on."""
        chat_id = session.chat_id
        try:
            text = path.read_text(encoding="utf-8")
            caption = step_caption(spec, text, session.language, session.requirements)
            if session.publish and spec.id in PUBLISH_STEPS:
                caption += "\n" + tr(session.language, f"next.{PUBLISH_STEPS[spec.id]}")
            if spec.id != "autotests":
                self.send_text(session, spec.artifact, text, caption)
                return
            self._bury(chat_id)
            when = tr(session.language, "tests.later", url=session.test_url) if session.test_url else tr(session.language, "tests.never")
            self.api.send_document(
                chat_id, "autotests.zip", _zip_tests(path.parent / "autotests"),
                f"{caption}\n{when}",
            )
            gaps = path.parent / "autotests" / MISSING_FILE
            if dict(count_rows({spec.id: text}))["Missing inputs"] != "0" and gaps.is_file():
                self.send_text(session, MISSING_FILE, gaps.read_text(encoding="utf-8"), tr(session.language, "missing.caption"))
        except ApiError as exc:
            print(f"sending {spec.artifact} failed: {exc}", flush=True)
            self._say_quietly(chat_id, tr(session.language, "send.failed", step=step_name(spec, session.language)))

    def publish_step(self, session: Session, spec: AgentSpec, run_dir: Path, running: bool = True) -> None:
        """Create the items of a finished step and send one picture of the list. A failure is reported and the run goes on.

        `running` is off when the whole run has already ended."""
        target, language = PUBLISH_STEPS[spec.id], session.language
        session.marks[target] = "run"
        self.show_progress(session)
        try:
            keys = publish_run(run_dir, (target,), apply=True, running=running)[target]
        except (ApiError, ConfigError, ProviderError, OSError, ValueError) as exc:
            session.marks[target] = "failed"
            if not isinstance(exc, (NothingCreated, ConfigError)):  # the write had begun, so the receipt refuses to repeat it
                session.broken_off[target] = len(getattr(exc, "created", ()))
            self.show_progress(session)
            self._say_quietly(session.chat_id, tr(language, "publish.failed" if running else "publish.failed.after", name=tr(language, f"step.{target}"), error=redact(str(exc))))
            return
        session.marks[target], session.created[target] = "done", len(keys)
        text = tr(language, f"created.{target}", n=len(keys)) + (f", {keys[0]} … {keys[-1]}" if len(keys) > 1 else f", {keys[0]}" if keys else "")
        if not keys or not signed_in():
            self._say_quietly(session.chat_id, text + ("\n" + tr(language, "picture.signin") if keys else ""))
            return
        try:
            self._bury(session.chat_id)
            self.api.send_photo(session.chat_id, f"{target}.png", capture_list(run_dir, target).read_bytes(),
                                text + "\n" + tr(language, "picture.proof"))
        except Exception as exc:  # the items exist: whatever the browser does, the chat must get their keys and the run goes on
            print(f"picture of {target} failed: {redact(str(exc))}", flush=True)
            self._say_quietly(session.chat_id, text + "\n" + tr(language, "picture.failed"))

    def ask_login(self, session: Session, run_dir: Path) -> dict[str, str] | None:
        """The values for signing in that the tests read, from the person who started the run. Empty without an answer, None after a cancel."""
        names = credentials_needed(run_dir)
        if not names:
            return {}
        language = session.language
        with self.lock:
            session.login = names
        self._say_quietly(session.chat_id, tr(language, "login.ask", url=session.test_url, names="\n".join(names), minutes=int(self.login_timeout // 60)),
                          [[(tr(language, "btn.nologin"), f"nologin:{session.id}")]])
        try:
            values = session.login_answer.get(timeout=self.login_timeout)
        except queue.Empty:
            values = {}
        finally:
            with self.lock:
                session.login = ()
        if not values:
            self.late_logins[session.chat_id] = (len(names), time.monotonic() + LATE_LOGIN)
        if values is not None:
            self._say_quietly(session.chat_id, tr(language, "login.taken" if values else "login.none"))
        return values

    def run_generated_tests(self, session: Session, run_dir: Path) -> None:
        """Execute the tests of a finished run on the allowed site and send the result with pictures. A failure is only reported."""
        chat_id = session.chat_id
        session.marks["tests"] = "run"
        self.show_progress(session)
        values = self.ask_login(session, run_dir)
        if values is None:
            session.marks["tests"] = "failed"
            return
        self.show_progress(session)
        secrets = tuple(values.values())
        try:
            data = run_tests(run_dir, url=session.test_url, settings=values, timeout=TEST_TIMEOUT, build=True)
        except Exception as exc:  # the run itself is done; the chat must still get its closing message
            print(f"tests were not run: {type(exc).__name__}: {redact(str(exc), secrets)}", flush=True)
            session.marks["tests"] = "failed"
            self.show_progress(session)
            self._say_quietly(chat_id, tr(session.language, "tests.failed", error=redact(str(exc), secrets)[:300]))
            return
        session.marks["tests"] = "done" if executed(data) else "failed"
        self.show_progress(session)
        self._say_quietly(chat_id, tests_summary(data, session.language))
        try:
            self.send_text(session, "test-run.md", (run_dir / "test-run.md").read_text(encoding="utf-8"), tr(session.language, "tests.caption"))
            bad = [r for r in data["results"] if r["state"] == "failed"]
            for result in bad[:MAX_TEST_PHOTOS]:
                shot = run_dir / SHOTS / f"{result['test'].rsplit('::', 1)[-1]}.png"
                if shot.is_file():
                    self._bury(chat_id)
                    self.api.send_photo(chat_id, shot.name, shot.read_bytes(), mask_pii(_test_line(result))[0][:1000])
        except (ApiError, OSError) as exc:
            print(f"sending the test results failed: {redact(str(exc))}", flush=True)

    def start_details(self, session: Session, run_dir: Path) -> None:
        """Take the pictures of the single items in the background, once per run, while the next steps go on."""
        if not (run_dir / "published.json").is_file() or not signed_in():
            return
        session.marks["details"] = "run"
        session.details = threading.Thread(target=self._details, args=(session, run_dir), daemon=True)
        session.details.start()

    def _details(self, session: Session, run_dir: Path) -> None:
        """Body of the background thread of `start_details`. Never raises."""
        try:
            capture(run_dir)
            session.marks["details"] = "done"
        except Exception as exc:  # the pictures can be taken again with `qa-agent-pipeline evidence`
            print(f"screenshots failed: {type(exc).__name__}: {redact(str(exc))}", flush=True)
            session.marks["details"] = "failed"

    def send_details(self, session: Session, run_dir: Path) -> None:
        """At the end of a run send the pictures of the single items as one archive. A failure is only reported."""
        if session.details is None:
            return
        self.show_progress(session)
        session.details.join(DETAILS_WAIT)
        shots = sorted(p for target in ("jira", "qase") for p in (run_dir / FOLDER / target).glob("*.png"))
        note = tr(session.language, "details.note", n=len(shots))
        if session.marks["details"] != "done":
            note += " " + tr(session.language, "details.partly")
        if not shots:
            self._say_quietly(session.chat_id, tr(session.language, "details.none"))
            return
        data = _zip_files(shots, run_dir / FOLDER)
        if len(data) > MAX_ARCHIVE:
            self._say_quietly(session.chat_id, f"{note} {tr(session.language, 'details.big')}")
            return
        try:
            self._bury(session.chat_id)
            self.api.send_document(session.chat_id, "evidence.zip", data, note)
        except ApiError as exc:
            print(f"sending evidence.zip failed: {redact(str(exc))}", flush=True)
            self._say_quietly(session.chat_id, f"{note} {tr(session.language, 'details.unsent')}")

    def _unpublished(self, session: Session) -> list[AgentSpec]:
        """The finished steps of a run whose results a person can still send to Jira or Qase.

        A target that failed before anything was created is one of them; a write that broke off is not, because it would be refused."""
        return [a for a in session.steps() if self.publish and (target := PUBLISH_STEPS.get(a.id))
                and session.marks.get(target) in (None, "failed") and target not in session.broken_off and target not in session.declined]

    def _publish_row(self, session: Session) -> list[tuple[str, str]]:
        """The button that creates what a finished run has not created yet. The run is kept until the next one starts."""
        self.finished[session.chat_id] = session
        left = [PUBLISH_STEPS[a.id] for a in self._unpublished(session)]
        return [(tr(session.language, f"btn.publish.{left[0] if len(left) == 1 else 'after'}"), f"post:{session.id}")]

    def _published(self, session: Session) -> str:
        """What the run created in Jira and Qase, for its closing message."""
        language = session.language
        made = [tr(language, f"made.{target}", n=n) for target, n in session.created.items()]
        lines = [tr(language, "made", items=", ".join(made))] if made else []
        lines += [tr(language, "made.partly", name=tr(language, f"step.{target}"), n=n) for target, n in session.broken_off.items()]
        return "\n".join(lines) or tr(language, "made.nothing")

    def _publish_after(self, session: Session) -> None:
        """Body of the thread that publishes the results of a finished run after a button. Never raises."""
        before, stopped = dict(session.created), False
        try:
            for spec in self._unpublished(session):
                if session.cancelled.is_set():
                    stopped = True
                    break
                self.publish_step(session, spec, session.run_dir, running=False)
            if session.created != before and not session.cancelled.is_set():
                self.start_details(session, session.run_dir)
                self.send_details(session, session.run_dir)
        except Exception as exc:  # the receipt in the run folder says what exists
            print(f"publishing failed: {type(exc).__name__}: {redact(str(exc))}", flush=True)
        finally:
            with self.lock:
                if self.sessions.get(session.chat_id) is session:
                    del self.sessions[session.chat_id]
            self._drop_progress(session)
        text = f"{self._published(session)}\n\n{session.progress()}"
        if stopped:
            text = f"{tr(session.language, 'publish.stopped')}\n{text}"
        self._say_quietly(session.chat_id, text, [self._publish_row(session)] if self._unpublished(session) else None)

    def _start_publishing(self, chat_id: int, session_id: str) -> str:
        """Publish the results of the last run of the chat. Returns a note for the button when that is not possible."""
        with self.lock:
            session = self.finished.get(chat_id)
            if not session or session.id != session_id or not self.publish:
                return self.tr(chat_id, "button.old")
            if any(s.thread for s in self.sessions.values()):
                return self.tr(chat_id, "busy.other")
            if chat_id in self.sessions:  # a new document that has not started; publishing would take its place
                return self.tr(chat_id, "post.draft")
            del self.finished[chat_id]
            session.cancelled.clear()  # a cancel at the end of the run was not about this
            session.thread = threading.Thread(target=self._publish_after, args=(session,), daemon=True)
            self.sessions[chat_id] = session
        session.thread.start()
        return ""


def _test_line(result: dict) -> str:
    """One test for the chat: the number of its case and what went wrong."""
    name = result["test"].rsplit("::", 1)[-1]
    number = re.match(r"test_tc_(\d+)_", name)
    return f"{'TC-' + number.group(1) if number else name}: {result['detail'].removeprefix('AssertionError: ')}"


def tests_summary(data: dict, language: str) -> str:
    """The result of the executed tests for the chat."""
    c = data["counts"]
    text = tr(language, "tests.head", url=data["url"], passed=c["passed"], failed=c["failed"])
    for state in ("blocked", "missing-input", "draft", "skipped", "error"):
        if c[state]:
            text += f"\n{tr(language, f'tests.{state}')}: {c[state]}"
    if data["timed_out"]:
        text += "\n" + tr(language, "tests.timeout")
    elif not executed(data):
        return tr(language, "tests.none", url=data["url"], code=data["exit_code"])
    bad = [_test_line(r)[:200] for r in data["results"] if r["state"] == "failed"]
    if bad:
        text += "\n\n" + "\n".join([tr(language, "tests.list"), *bad[:15]]) + "\n\n" + tr(language, "tests.hint")
    return text


def _zip_tests(folder: Path) -> bytes:
    """The generated test files and `MISSING.md` as a zip archive."""
    return _zip_files([*sorted(folder.rglob("*.py")), *folder.glob("MISSING.md")], folder)


def _zip_files(files: list[Path], folder: Path) -> bytes:
    """These files of `folder` as a zip archive."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(folder))
    return buf.getvalue()
