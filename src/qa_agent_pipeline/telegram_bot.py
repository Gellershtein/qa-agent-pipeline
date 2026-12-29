"""Telegram front end: requirements arrive as a message or file, a menu and buttons steer the run, artifacts go back as files.

It adds no analysis of its own; it calls `run_pipeline` in a background thread and follows it through a `RunControl`.
Only chats on the allow-list can start a run, so a stranger cannot spend the owner's model quota; a guest reads the pages about the
project and nothing else. Masking happens inside
the pipeline before any model call. A button can repeat a step or cancel a run, never skip a gate or a blocker.
With TELEGRAM_TEST_HOSTS the generated tests of a finished run are executed against a site that the owner allowed, see `testrun`.
With TELEGRAM_PUBLISH=on a button also publishes the tasks to Jira and the cases to Qase as soon as their step is done.
Started from the CLI; the HTTP transport is injectable for tests. The first thing a chat does is choose its language: the texts are in `bot_texts`, and the agents write in it too."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .agents import AGENTS
from .bot_about import document, pages
from .bot_chat import inline_keyboard, reply_keyboard
from .bot_control import ChatControl
from .bot_results import Results
from .bot_session import MIN_TEXT, Answered, Session, clarifications, questions_from, step_caption
from .bot_settings import (
    MAX_PER_MINUTE,
    LINK,
    RateLimit,
    hosts_from_env,
    limit_from_env,
    owner_from_env,
    people_from_env,
    publish_from_env,
    tested_site,
)
from .bot_texts import CHOOSE, DEFAULT, KEYS, LANGUAGES, tr
from .connectors.errors import ApiError, ConfigError
from .connectors.http import Transport, env, http_timeout, redact, urllib_transport
from .gates import HumanEscalation
from .injection import LEAK_MARK, policy_from_env
from .pipeline import InjectionStop, NotRequirements, RunCancelled, RunResult, run_pipeline
from .providers import LLMProvider, ProviderError
from .supervisor import mode_from_env as orchestrator_from_env
from .telegram_api import TelegramApi

MAX_UPLOAD = 200_000  # bytes of requirements text we accept, checked on the reported size and on the downloaded bytes
DECISION_TIMEOUT = 3600  # seconds a run waits for a button before it is cancelled
QUESTIONS_TIMEOUT = 180  # seconds a run waits after the review for somebody who wants to answer its questions; then it goes on
PUBLISH_TIMEOUT = 3600  # seconds a run waits for the decision about Jira or Qase; then it goes on and creates nothing
ANSWERS_TIMEOUT = 900  # seconds it waits for the answers once a person has said that they come
# Injection policy of the bot when TELEGRAM_ON_INJECTION is unset: anyone in a chat can send a file, so findings of medium
# severity stop the run too. R2T_ON_INJECTION is for the command line and never weakens the bot.
BOT_DEFAULT_POLICY = "strict"

COMMANDS = ("start", "about", "example", "status", "cancel", "language", "help")  # the menu next to the input field
GUEST_COMMANDS = ("start", "about", "language")  # the menu of everybody who is not on the allow-list
GUEST_KEYBOARD = (("about", "language"),)
GUEST_PER_MINUTE = 15  # messages and buttons served per guest in a minute
GUESTS_PER_MINUTE = 90  # and of all guests together
LOGIN_TIMEOUT = 600  # seconds the tests wait for a user name and a password; then they start without them
PEOPLE_FILE = "bot-people.json"  # in the folder of the runs: user name of the allow-list -> chat id, set at the first message
LANGUAGE_FILE = "bot-languages.json"  # in the folder of the runs: chat id -> language, so a restart does not ask again
# Start buttons that end the run early, and the last agent of each: the autotests take most of the time and are not always needed.
SHORT_RUNS = {"cases": "test-model", "check": "review"}


class Bot(Results):
    """Long-polling bot. The polling thread answers commands and buttons, one background thread runs the pipeline."""

    def __init__(self, api: TelegramApi, provider: LLMProvider, allowed_chats: set[int], out_dir: str | Path = "runs",
                 per_minute: int = MAX_PER_MINUTE, publish: bool = False,
                 test_hosts: frozenset[str] = frozenset(), languages: dict[int, str] | None = None,
                 allowed_names: frozenset[str] = frozenset(), owner: str = "") -> None:
        if not allowed_chats and not allowed_names:
            raise ConfigError("TELEGRAM_ALLOWED_CHATS is empty: refusing to serve everyone with your model")
        self.api, self.provider, self.allowed, self.out_dir = api, provider, set(allowed_chats), Path(out_dir)
        self.names = allowed_names
        self.owner = owner  # user name that a guest can write to
        self.people_unknown = False  # the file of the people is damaged, so nobody can say which names have been used
        self.people = self._load_people()  # user name -> chat id
        self.allowed |= set(self.people.values())
        self.login_timeout: float = LOGIN_TIMEOUT
        self.ask_pause: float = 3.0  # seconds before a question is sent again, longer after each failure
        self.late_logins: dict[int, tuple[int, float]] = {}  # chat id -> (lines of the values nobody sent in time, until when)
        self.sessions: dict[int, Session] = {}  # chat id -> its current document
        self.lock = threading.Lock()  # guards `sessions` and `Session.waiting`
        self.limit = RateLimit(per_minute)
        self.guest_limit, self.all_guests = RateLimit(GUEST_PER_MINUTE), RateLimit(GUESTS_PER_MINUTE)
        self.guest_languages: dict[int, str] = {}  # chat id -> language; in memory only, so a restart asks again
        self.test_hosts = test_hosts
        self.publish = publish  # the owner allows the chats to create items in Jira and Qase
        self.decision_timeout: float = DECISION_TIMEOUT
        self.questions_timeout: float = QUESTIONS_TIMEOUT
        self.publish_timeout: float = PUBLISH_TIMEOUT
        self.answers_timeout: float = ANSWERS_TIMEOUT
        self.finished: dict[int, Session] = {}  # chat id -> its last run when its results were not published
        self.ended: dict[int, Session] = {}  # chat id -> its last run when the review ended it with questions that can still be answered
        self.languages = dict(languages) if languages is not None else self._load_languages()
        self.held: dict[int, list[dict]] = {}  # chat id -> the messages that wait until the chat has chosen its language

    @classmethod
    def from_env(cls, provider: LLMProvider, transport: Transport = urllib_transport) -> "Bot":
        """Build a bot from TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_CHATS (comma-separated chat ids and @names)."""
        token = env("TELEGRAM_BOT_TOKEN")
        orchestrator_from_env()  # a wrong value must stop the start, not the first run
        policy_from_env(BOT_DEFAULT_POLICY, "TELEGRAM_ON_INJECTION")
        allowed, names = people_from_env()
        return cls(TelegramApi(token, transport), provider, allowed, allowed_names=names, per_minute=limit_from_env(),
                   publish=publish_from_env(), test_hosts=hosts_from_env(), owner=owner_from_env())

    # --- the allow-list ---

    def _load_people(self) -> dict[str, int]:
        """The chats of the listed user names that have written before. A name that left the list loses its access here.

        A damaged file does not make the names new again: until it is repaired or deleted, no name opens the bot."""
        people: dict[str, int] = {}
        try:
            saved = dict(json.loads((self.out_dir / PEOPLE_FILE).read_text(encoding="utf-8")).items())
            people = {name: chat for name, chat in saved.items() if type(chat) is int}
            self.people_unknown = len(people) < len(saved)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            self.people_unknown = True
        if self.people_unknown and self.names:
            print(f"{PEOPLE_FILE} is damaged: no new user name is let in until the file is repaired or deleted", flush=True)
        return {name: chat for name, chat in people.items() if name in self.names}

    def _admit(self, chat: dict) -> bool:
        """True when this private chat belongs to a listed user name that writes for the first time.

        The name works once, like an invitation: from then on the chat id counts, because a name can be given up and taken by a stranger."""
        name = str(chat.get("username") or "").lower()
        if chat.get("type") != "private" or name not in self.names or name in self.people or self.people_unknown:
            return False
        self.people[name] = chat["id"]
        self.allowed.add(chat["id"])
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            draft = self.out_dir / f"{PEOPLE_FILE}.tmp"  # replaced in one move: a stop in the middle must not damage the list
            draft.write_text(json.dumps(self.people), encoding="utf-8")
            draft.replace(self.out_dir / PEOPLE_FILE)
        except OSError as exc:
            print(f"the chat of a listed user name was not saved: {exc}", flush=True)
        return True

    # --- the language of a chat ---

    def _load_languages(self) -> dict[int, str]:
        """The saved choices of the allowed chats; an unreadable file only means that the bot asks again."""
        try:
            saved = json.loads((self.out_dir / LANGUAGE_FILE).read_text(encoding="utf-8"))
            return {int(chat): code for chat, code in saved.items() if int(chat) in self.allowed and code in LANGUAGES}
        except (OSError, ValueError, AttributeError):
            return {}

    def ask_language(self, chat_id: int) -> None:
        """Show the buttons with the languages."""
        self.say(chat_id, CHOOSE, [[(name, f"lang:{code}") for code, name in LANGUAGES.items()]])

    def _set_menu(self, chat_id: int, code: str) -> None:
        """Give an allowed chat the full command menu in its language."""
        try:
            self.api.call("setMyCommands", {"commands": _menu(code), "scope": {"type": "chat", "chat_id": chat_id}})
        except ApiError as exc:
            print(f"warning: {exc}", flush=True)

    def _set_language(self, chat_id: int, code: str) -> None:
        """Remember the language, translate the command menu of the chat and go on with the messages that waited for the choice."""
        first = chat_id not in self.languages
        self.languages[chat_id] = code
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            (self.out_dir / LANGUAGE_FILE).write_text(json.dumps(self.languages), encoding="utf-8")
        except OSError as exc:
            print(f"the language was not saved: {exc}", flush=True)
        self._set_menu(chat_id, code)
        session = self.sessions.get(chat_id)
        if session:
            session.language = code
        held = self.held.pop(chat_id, [])
        while held and not self._means_something(held[0]):  # small talk before the first command or requirements
            held.pop(0)
        if not first:
            self.say(chat_id, self.tr(chat_id, "language.later" if self._running(chat_id) else "language.set"), keys=True)
            if session and not session.thread:  # the menu with the start buttons in the new language
                self._offer(chat_id, session.parts, session.is_example)
        elif not held:
            self._on_command(chat_id, "/start")
        else:
            if not (held[0].get("text") or "").startswith("/"):  # no greeting follows, so the keyboard comes with a short message
                self.say(chat_id, self.tr(chat_id, "language.set"), keys=True)
            for message in held:
                text = message.get("text") or ""
                if text.startswith("/"):
                    self._on_command(chat_id, _command(text))
                else:
                    self._on_requirements(chat_id, message)

    def _means_something(self, message: dict) -> bool:
        """Is this message a command, a file or a text long enough for requirements? Nothing is downloaded."""
        return bool((message.get("text") or "").startswith("/") or message.get("document") or self.requirements_from(message))

    # --- messages to the chat ---

    # --- incoming updates ---

    def requirements_from(self, message: dict, more: bool = False) -> tuple[str, str] | None:
        """(file name, text) of a message, `link` instead of the name for a bare link and nothing for plain text: a small .md/.txt attachment with its caption, or plain text.

        The first message needs at least 20 characters or a link; with `more` a short addition is accepted too.
        Returns None for anything else (commands, short text, other file types, oversized files)."""
        doc = message.get("document")
        if doc:
            name = doc.get("file_name", "").lower()
            if not name.endswith((".md", ".txt")) or doc.get("file_size", 0) > MAX_UPLOAD:
                return None
            path = self.api.call("getFile", {"file_id": doc["file_id"]})["file_path"]
            data = self.api.download(path)
            if len(data) > MAX_UPLOAD:
                return None
            text, caption = data.decode("utf-8", "replace").strip(), (message.get("caption") or "").strip()
            if caption and name not in caption.lower():  # a caption that only repeats the file name says nothing
                text = f"{caption}\n\n{text}"
            return doc["file_name"], text
        text = (message.get("text") or "").strip()
        if not text or text.startswith("/") or not (more or len(text) >= MIN_TEXT or LINK.search(text)):
            return None
        return "" if LINK.sub("", text).strip() else "link", text

    def handle(self, update: dict) -> None:
        """Process one update. A chat outside the allow-list only gets the pages about the project."""
        query = update.get("callback_query")
        message = (query or {}).get("message") or update.get("message") or {}
        chat_id = message.get("chat", {}).get("id")
        if chat_id is None:
            return
        if chat_id not in self.allowed and not self._admit(message["chat"]):
            self._on_guest(chat_id, query, message)
            return
        serve, warn = self.limit.allow(chat_id)
        if not serve:
            if warn:
                self.say(chat_id, self.tr(chat_id, "limit", n=self.limit.per_minute))
            return
        if query:
            self._on_button(chat_id, query, message)
            return
        self._bury(chat_id)
        text = message.get("text") or ""
        text = KEYS.get(text.strip(), text)
        session = self._running(chat_id)
        if session and session.login and text and not text.startswith("/"):
            self._on_login(session, text, message.get("message_id"))
            return
        if self._is_late_login(chat_id, text):  # before the answers: a password must not get into the requirements
            self._delete_login(chat_id, message.get("message_id"))
            self.say(chat_id, self.tr(chat_id, "login.late"))
            return
        if message.get("document") and self._answers_open(chat_id):
            self._on_answers_file(chat_id, message)
            return
        if text and not text.startswith("/") and self._on_answers(chat_id, text):
            return
        if chat_id not in self.languages:
            self.held.setdefault(chat_id, []).append(message)
            self.ask_language(chat_id)
        elif text.startswith("/"):
            self._on_command(chat_id, _command(text))
        else:
            self._on_requirements(chat_id, message)

    def _answers_open(self, chat_id: int) -> bool:
        """True while the next message of this chat is taken as the answers to the questions of a review."""
        session = self._running(chat_id)
        if not session:
            ended = self.ended.get(chat_id)
            return bool(ended and ended.answering)
        with self.lock:
            return session.answering or bool(session.waiting and session.questions and session.asked == "review")

    def _on_answers_file(self, chat_id: int, message: dict) -> None:
        """Take the answers from a .md or .txt file. The question stays open when the file cannot be read."""
        try:
            part = self.requirements_from(message, more=True)
        except ApiError as exc:
            print(f"downloading a file failed: {exc}", flush=True)
            self.say(chat_id, self.tr(chat_id, "file.failed"))
            return
        if part is None or not part[1]:
            self.say(chat_id, self.tr(chat_id, "answers.file"))
        elif not self._on_answers(chat_id, part[1]):  # the question closed while the file was downloaded
            self.say(chat_id, self.tr(chat_id, "answers.late"))

    def _on_answers(self, chat_id: int, text: str) -> bool:
        """Take a message as the answers to the questions of the review. False when no question is open in this chat."""
        session = self._running(chat_id)
        if not session:
            ended = self.ended.get(chat_id)
            if not ended or not ended.answering:
                return False
            self._restart(ended, text)
            return True
        with self.lock:
            asked = bool(session.waiting and session.questions and "review" == session.asked)
            if not asked and not session.answering:
                return False
            session.answers.put(text)
            session.answering, session.waiting = False, ""
            if asked:  # sent at once, without the button
                session.decisions.put("answer")
        return True

    def _restart(self, old: Session, answers: str) -> None:
        """Start the run once more with the questions and the answers added to the requirements, and send the new document."""
        chat_id, language = old.chat_id, old.language
        parts = [*old.parts, (tr(language, "part.answers"), clarifications(old.questions, answers, language))]
        if sum(len(text.encode()) for _, text in parts) > MAX_UPLOAD:
            self._say_quietly(chat_id, tr(language, "too.big"))
            return
        session = Session(chat_id, parts, language, answered=True, before=old)
        with self.lock:
            busy = any(s.thread for s in self.sessions.values())
            if not busy:
                self.sessions[chat_id] = session
        if busy or not self._start(session, old.by_step, old.publish, old.stop_after):
            old.answering = True
            self.ended[chat_id] = old
            self._say_quietly(chat_id, tr(language, "answers.busy"))
            return
        self.ended.pop(chat_id, None)
        try:
            self.send_masked(chat_id, "requirements.md", session.requirements.encode(), tr(language, "answers.taken"))
        except ApiError as exc:
            print(f"sending requirements.md failed: {exc}", flush=True)

    def _on_login(self, session: Session, text: str, message_id: int | None) -> None:
        """Take the values the tests wait for and delete the message that carried them. They are not logged, saved or shown to a model."""
        chat_id = session.chat_id
        self._delete_login(chat_id, message_id)
        values = [line.strip() for line in text.splitlines() if line.strip()]
        with self.lock:
            names = session.login
            fits = len(values) == len(names) and all(len(v) >= 4 for v in values)
            if names and fits:
                session.login = ()
        if not names:  # the wait ended a moment ago
            self.say(chat_id, self.tr(chat_id, "login.late"))
            return
        if fits:
            session.login_answer.put(dict(zip(names, values)))
        else:
            self.say(chat_id, self.tr(chat_id, "login.wrong", n=len(names), names="\n".join(names)))

    def _delete_login(self, chat_id: int, message_id: int | None) -> None:
        """Delete a message with values for signing in; ask the person to do it when Telegram refuses."""
        try:
            self.api.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
        except ApiError:
            self._say_quietly(chat_id, self.tr(chat_id, "login.undeleted"))

    def _is_late_login(self, chat_id: int, text: str) -> bool:
        """Does the message look like the values that the tests no longer wait for: as many lines, each one word, no address?"""
        count, until = self.late_logins.get(chat_id, (0, 0.0))
        if not count or time.monotonic() > until:
            return False
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return len(lines) == count and all(
            len(line) >= 4 and len(line.split()) == 1 and "://" not in line and not line.startswith("/") for line in lines
        )

    def _on_guest(self, chat_id: int, query: dict | None, message: dict) -> None:
        """Serve a person who is not on the allow-list: a choice of language, a greeting and the pages about the project.

        Nothing a guest sends is stored, downloaded or shown to the model. Only the language is remembered, in memory. Groups and everything over the limits get no answer."""
        if message.get("chat", {}).get("type") != "private":
            return
        if len(self.guest_limit.seen) > 1000:
            self.guest_limit.seen.clear()
            self.guest_languages.clear()
            self.guest_limit.warned.clear()
        if not self.guest_limit.allow(chat_id)[0] or not self.all_guests.allow(0)[0]:
            return
        action, _, rest = ((query or {}).get("data") or "").partition(":")
        text = (message.get("text") or "").strip() if not query else ""
        language = self.guest_languages.get(chat_id, "")
        if action == "about":
            self.show_about(chat_id, rest, message.get("message_id"))
        elif action == "lang" and rest in LANGUAGES:
            self._drop_buttons(chat_id, message.get("message_id"))
            self.guest_languages[chat_id] = rest
            self._greet_guest(chat_id, rest)
        elif KEYS.get(text) == "/about":  # the label tells the language, nothing about the guest has to be remembered
            self.show_about(chat_id, next(code for code in LANGUAGES if tr(code, "key.about") == text))
        elif query or not language or KEYS.get(text, text) == "/language":
            self.ask_language(chat_id)
        elif text == "/start":
            self._greet_guest(chat_id, language)
        elif text == "/about":
            self.show_about(chat_id, language)
        else:
            self._send_guest(chat_id, tr(language, "guest.closed", chat=chat_id), self._owner_row(language))
        if query:
            self._answer(query)

    def _greet_guest(self, chat_id: int, language: str) -> None:
        """The greeting with the keyboard, and the button to the owner in a message of its own: Telegram accepts one of the two under a text."""
        self._send_guest(chat_id, tr(language, "guest", chat=chat_id), reply_keyboard(language, GUEST_KEYBOARD, "key.hint.guest"))
        if self.owner:
            self._send_guest(chat_id, tr(language, "guest.owner"), self._owner_row(language))

    def _owner_row(self, language: str) -> dict | None:
        """The button that opens a chat with the owner; None when the owner has not given a user name."""
        return inline_keyboard([[(tr(language, "btn.owner"), f"https://t.me/{self.owner}")]]) if self.owner else None

    def _send_guest(self, chat_id: int, text: str, markup: dict | None) -> None:
        """Send a fixed text of the program to a guest."""
        self.api.call("sendMessage", {"chat_id": chat_id, "text": text, **({"reply_markup": markup} if markup else {})})

    def show_about(self, chat_id: int, rest: str, message_id: int | None = None) -> None:
        """The list of pages (`ru`), one page (`ru:2`) or all of them as a file (`ru:all`), in place of the message `message_id`."""
        language, _, which = rest.partition(":")
        if language not in LANGUAGES:
            return
        found = pages(language)
        if which == "all":
            self._bury(chat_id)
            self.api.send_document(chat_id, "about.md", document(language).encode(), tr(language, "project.file"))
        elif which.isascii() and which.isdigit() and int(which) < len(found):
            n = int(which)
            row = [(tr(language, "btn.about.index"), f"about:{language}")]
            if n:
                row.insert(0, ("⬅️", f"about:{language}:{n - 1}"))
            if n + 1 < len(found):
                row.append(("➡️", f"about:{language}:{n + 1}"))
            self._show(chat_id, "\n\n".join(found[n]), [row], message_id)
        else:
            topics = [[(title, f"about:{language}:{n}")] for n, (title, _) in enumerate(found)]
            self._show(chat_id, tr(language, "project.index"), [*topics, [(tr(language, "btn.about.all"), f"about:{language}:all")]], message_id)

    def _on_command(self, chat_id: int, command: str) -> None:
        """Answer a command of the menu."""
        if command in ("/start", "/help"):
            publish = self.tr(chat_id, "publish.on" if self.publish else "publish.off")
            tests = self.tr(chat_id, "tests.on", hosts=", ".join(sorted(self.test_hosts))) if self.test_hosts else self.tr(chat_id, "tests.off")
            text = self.tr(chat_id, "welcome", publish=publish) if command == "/start" else self.tr(chat_id, "help", publish=publish, tests=tests)
            self.say(chat_id, text, keys=True)
        elif command == "/about":
            self.show_about(chat_id, self.languages.get(chat_id, DEFAULT))
        elif command == "/language":
            self.ask_language(chat_id)
        elif command == "/example":
            self._offer_example(chat_id)
        elif command == "/status":
            session = self._running(chat_id)
            if not session:
                self.say(chat_id, self.tr(chat_id, "idle", guide=self.tr(chat_id, "guide")))
            else:
                self.say(chat_id, session.progress() + ("\n\n" + self.tr(chat_id, "waiting") if session.waiting else ""))
        elif command == "/cancel":
            self._cancel(chat_id)
        else:
            self.say(chat_id, self.tr(chat_id, "unknown.command", guide=self.tr(chat_id, "guide")))

    def _on_requirements(self, chat_id: int, message: dict) -> None:
        """Add the message to the document that is being collected, or start a new one, and ask how to run it."""
        if self._running(chat_id):
            self.say(chat_id, self.tr(chat_id, "busy"))
            return
        pending = self.sessions.get(chat_id)
        if pending and pending.is_example:
            pending = None
        try:
            part = self.requirements_from(message, more=pending is not None)
        except ApiError as exc:
            print(f"downloading a file failed: {exc}", flush=True)
            self.say(chat_id, self.tr(chat_id, "file.failed"))
            return
        if part is None:
            self.say(chat_id, self.tr(chat_id, "guide"))
            return
        parts = [*(pending.parts if pending else []), part]
        if sum(len(text.encode()) for _, text in parts) > MAX_UPLOAD:
            self.say(chat_id, self.tr(chat_id, "too.big"))
            return
        self._offer(chat_id, parts)

    def _offer(self, chat_id: int, parts: list[tuple[str, str]], is_example: bool = False) -> None:
        """Remember a document that has not started yet and show its start buttons. The previous menu is removed.

        Telegram delivers a link, a file and a comment as separate messages, so all of them end up in one document."""
        old = self.sessions.get(chat_id)
        session = Session(chat_id, parts, self.languages.get(chat_id, DEFAULT), is_example)
        with self.lock:
            self.sessions[chat_id] = session
        self.ended.pop(chat_id, None)  # new requirements close the questions of the last run
        if old and old.menu_id is not None:
            try:
                self.api.call("deleteMessage", {"chat_id": chat_id, "message_id": old.menu_id})
            except ApiError:
                self._drop_buttons(chat_id, old.menu_id)  # too old to delete
        cancel = [(self.tr(chat_id, "btn.cancel"), f"cancel:{session.id}")]
        start = [[(self.tr(chat_id, f"btn.{way}"), f"{way}:{session.id}")] for way in ("all", *SHORT_RUNS, "pub", "steps") if way != "pub" or self.publish]
        kinds = {"": self.tr(chat_id, "part.message"), "link": self.tr(chat_id, "part.link")}
        names = ", ".join(kinds.get(name, name) for name, _ in parts)
        if is_example:
            session.menu_id = self.say(chat_id, self.tr(chat_id, "got.example"), [*start, cancel])
        elif session.only_links():
            session.menu_id = self.say(chat_id, self.tr(chat_id, "got.links", names=names), [cancel])
        else:
            session.menu_id = self.say(chat_id, self.tr(chat_id, "got.all", names=names), [*start, cancel])

    def _offer_example(self, chat_id: int) -> None:
        """Send the example document and offer to run it."""
        if self._running(chat_id):
            self.say(chat_id, self.tr(chat_id, "busy"))
            return
        example = self.tr(chat_id, "example")
        self.api.send_document(chat_id, "example.md", example.encode(), self.tr(chat_id, "example.caption"))
        self._offer(chat_id, [("example.md", example)], is_example=True)

    def _on_button(self, chat_id: int, query: dict, message: dict) -> None:
        """Act on a button. A button of a finished run or of an answered question only says that it is out of date."""
        action, _, rest = (query.get("data") or "").partition(":")
        session_id, _, token = rest.partition(":")
        note, busy = "", False
        ended = self.ended.get(chat_id)
        if action == "lang" and rest in LANGUAGES:
            self._drop_buttons(chat_id, message.get("message_id"))
            self._set_language(chat_id, rest)
        elif chat_id not in self.languages:
            self.ask_language(chat_id)
        elif action == "about":
            self.show_about(chat_id, rest, message.get("message_id"))
        elif action == "example":
            self._offer_example(chat_id)
        elif action in ("fix", "stop") and (self._running(chat_id) or ended and ended.id != session_id):  # a button of an earlier run
            note = self.tr(chat_id, "button.old")
            self._drop_buttons(chat_id, message.get("message_id"))
        elif action == "post":
            note = self._start_publishing(chat_id, session_id)
            busy = note in (self.tr(chat_id, "busy.other"), self.tr(chat_id, "post.draft"))
            if not busy:
                self._drop_buttons(chat_id, message.get("message_id"))
        elif action == "go":
            note = self._go_on(chat_id, session_id)
            if note != self.tr(chat_id, "busy.other"):  # the button stays usable while the bot is busy
                self._drop_buttons(chat_id, message.get("message_id"))
        elif action == "answer" and not token:  # the review ended the run; in a run that goes on the button has a token
            if ended and ended.id == session_id and not self._running(chat_id):
                ended.answering = True
                self.say(chat_id, self.tr(chat_id, "answers.send"))
            else:
                note = self.tr(chat_id, "button.old")
            self._drop_buttons(chat_id, message.get("message_id"))
        elif action == "fix":
            self.ended.pop(chat_id, None)
            self.say(chat_id, self.tr(chat_id, "fix"))
            self._drop_buttons(chat_id, message.get("message_id"))
        elif action == "stop":  # the run has already ended at the blocker; this closes the question in the chat
            self.ended.pop(chat_id, None)
            self.say(chat_id, self.tr(chat_id, "stopped"))
            self._drop_buttons(chat_id, message.get("message_id"))
        else:
            session = self.sessions.get(chat_id)
            if not session or session.id != session_id:
                note = self.tr(chat_id, "button.old")
            elif action in ("all", "steps", *SHORT_RUNS) or (action == "pub" and self.publish):
                if not self._start(session, by_step=action == "steps", publish=action == "pub", stop_after=SHORT_RUNS.get(action)):
                    note, busy = self.tr(chat_id, "busy.other"), True
            elif action == "cancel":
                self._cancel(chat_id)
            elif action == "nologin" and session.login:
                session.login = ()
                session.login_answer.put({})
            elif not self._decide(session, token, action):
                note = self.tr(chat_id, "button.old")
            if not busy:  # the start buttons stay usable while the bot is busy
                self._drop_buttons(chat_id, message.get("message_id"))
        self._answer(query, note)

    # --- the run ---

    def _running(self, chat_id: int) -> Session | None:
        """The session of the chat if its run has started and not finished."""
        session = self.sessions.get(chat_id)
        return session if session and session.thread else None

    def _decide(self, session: Session, token: str, action: str) -> bool:
        """Hand a decision to the waiting run. Returns False when the question is not open any more (a second press)."""
        with self.lock:
            if not token or session.waiting != token or action not in ("next", "rest", "retry", "publish", "skip", "answer"):
                return False
            session.waiting = ""
            session.answering = action == "answer"  # from this moment, because the message may come before the run wakes up
            session.decisions.put(action)
        return True

    def _cancel(self, chat_id: int) -> None:
        """Cancel the run of a chat, forget a document that has not started or stop waiting for the answers to a stopped run.

        A model call that is under way is not cut off."""
        with self.lock:
            session = self.sessions.get(chat_id)
            if session and not session.thread:
                del self.sessions[chat_id]
            ended = self.ended.get(chat_id)
            answers_open = bool(not session and ended and ended.answering)
            if answers_open:  # the next message is a new document again
                del self.ended[chat_id]
            waiting = bool(session and session.waiting)
            if session:
                session.cancelled.set()
                if waiting:
                    session.decisions.put("cancel")
                if session.answering:
                    session.answering = False
                    session.answers.put("")
                if session.login:  # the tests wait for the values: nothing more comes
                    session.login = ()
                    session.login_answer.put(None)
        if answers_open or session and not session.thread:
            self.say(chat_id, self.tr(chat_id, "cancel.done", guide=self.tr(chat_id, "guide")))
        elif not session:
            self.say(chat_id, self.tr(chat_id, "cancel.none"))
        elif not waiting:
            self.say(chat_id, self.tr(chat_id, "cancel.later"))

    def _start(self, session: Session, by_step: bool, publish: bool = False, stop_after: str | None = None) -> bool:
        """Start the run in a background thread. Returns False while any run is active: the bot serves one at a time,
        because parallel runs would only slow each other down on a local model."""
        with self.lock:
            if any(s.thread for s in self.sessions.values()):
                return False
            session.by_step, session.publish, session.stop_after = by_step, publish, stop_after
            session.file_language = session.language
            session.ask_publish = self.publish and not by_step and not publish
            session.test_url = "" if stop_after else tested_site(session.requirements, self.test_hosts)
            session.thread = threading.Thread(target=self._work, args=(session,), daemon=True)
        session.thread.start()
        return True

    def _work(self, session: Session) -> None:
        """Body of the run's thread: run the pipeline and tell the chat how it ended. Never raises."""
        text, buttons, answers = "", None, ""
        self.finished.pop(session.chat_id, None)
        self.ended.pop(session.chat_id, None)
        try:
            self._say_quietly(session.chat_id, tr(session.language, "checking"))
            result = run_pipeline(
                session.requirements, self.provider, self.out_dir,
                on_injection=policy_from_env(BOT_DEFAULT_POLICY, "TELEGRAM_ON_INJECTION"), control=ChatControl(self, session),
                source="telegram", intake=True, language=session.file_language, orchestrator=orchestrator_from_env(),
                stop_after=session.stop_after,
            )
            if session.test_url and not session.cancelled.is_set():
                self.run_generated_tests(session, result.run_dir)
            self.send_details(session, result.run_dir)
            text = _summary(result, session.language, short=session.stop_after is not None)
            if session.stop_after == "review" and session.questions:
                text += "\n" + tr(session.language, "answers.offer")
                buttons = [self._answer_row(session)]
            text += "\n" + self._published(session)
            if self._unpublished(session):
                session.run_dir = result.run_dir
                buttons = [*(buttons or []), self._publish_row(session)]
        except Answered as exc:
            text, answers = tr(session.language, "answers.restart"), exc.answers
        except RunCancelled:
            text = tr(session.language, "run.cancelled")
        except (NotRequirements, InjectionStop):  # no details: they would only help to rephrase an attack
            text = tr(session.language, "answers.refused" if session.before else "refusal")
            buttons = self._refused_rows(session.before) if session.before else None
        except HumanEscalation as exc:
            text = self._explain_stop(session, exc)
            buttons = [[(tr(session.language, f"btn.{action}"), f"{action}:{session.id}")] for action in ("fix", "stop")]
            session.blocked = True
            if exc.step == "review" and session.questions:
                buttons.insert(0, self._answer_row(session))
        except (ProviderError, ApiError, OSError, ValueError) as exc:
            text = tr(session.language, "run.failed", error=redact(str(exc)))
        except Exception as exc:  # the chat must learn that the run is over; the details stay on the owner's screen
            print(f"run failed: {type(exc).__name__}: {exc}", flush=True)
            text = tr(session.language, "run.crashed")
        finally:
            with self.lock:
                if self.sessions.get(session.chat_id) is session:
                    del self.sessions[session.chat_id]
        if session.progress_id is not None:  # the last message of the run says how it ended and shows all steps
            session.marks = {step: "failed" if mark == "run" else mark for step, mark in session.marks.items()}
            self._drop_progress(session)
            text = f"{text[:3400]}\n\n{session.progress()}"
        self._say_quietly(session.chat_id, text, buttons)
        if answers:
            self._restart(session, answers)

    def _answer_row(self, session: Session) -> list[tuple[str, str]]:
        """The button that answers the questions of a run that has ended. The run is kept until new requirements come."""
        self.ended[session.chat_id] = session
        return [(tr(session.language, "btn.answer"), f"answer:{session.id}")]

    def _refused_rows(self, before: Session) -> list[list[tuple[str, str]]]:
        """The buttons after refused answers: write them again, or go on without them.

        There is nothing to go on with when a blocker stopped the first run or when it was only a review."""
        rows = [self._answer_row(before)]
        if not before.blocked and before.stop_after != "review":
            rows.append([(tr(before.language, "btn.go"), f"go:{before.id}")])
        return rows

    def _go_on(self, chat_id: int, session_id: str) -> str:
        """Run the requirements again without the refused answers. Returns a note for the button when that is not possible."""
        old = self.ended.get(chat_id)
        if not old or old.id != session_id or old.blocked or self._running(chat_id):
            return self.tr(chat_id, "button.old")
        session = Session(chat_id, old.parts, self.languages.get(chat_id, DEFAULT), answered=True)
        with self.lock:
            if any(s.thread for s in self.sessions.values()):
                return self.tr(chat_id, "busy.other")
            if chat_id in self.sessions:  # a new document is being collected
                return self.tr(chat_id, "button.old")
            self.sessions[chat_id] = session
        if not self._start(session, old.by_step, old.publish, old.stop_after):
            with self.lock:
                del self.sessions[chat_id]
            return self.tr(chat_id, "busy.other")
        return ""

    def _explain_stop(self, session: Session, exc: HumanEscalation) -> str:
        """The message after a stop: the reason and the questions of the review, which is sent as a file too.

        The review is left out when the run never reached it or when it was withheld after a prompt leak."""
        text = tr(session.language, "run.stop", reason=exc)
        run_dir = getattr(exc, "run_dir", None)
        review = run_dir / "review.md" if run_dir else None
        if exc.step != "review" or not review or not review.is_file():
            return text
        content = review.read_text(encoding="utf-8")
        if content.startswith(LEAK_MARK):
            return text
        try:
            self.send_text(session, "review.md", content, step_caption(AGENTS[0], content, session.language))
        except ApiError as error:
            print(f"sending review.md failed: {error}", flush=True)
        questions = session.questions = questions_from(content, session.language)
        return f"{text}\n\n{questions}" if questions else text

    # --- polling ---

    def prepare(self) -> str:
        """Check the token, publish the command menu and the description of the bot; returns the bot's user name.

        Raises ConfigError when Telegram rejects the token. Any other failure is left to the polling loop, which retries."""
        name = ""
        try:
            name = self.api.call("getMe").get("username", "")
            for code, extra in (("en", {}), ("ru", {"language_code": "ru"})):  # English for every app that is not in Russian
                self.api.call("setMyCommands", {"commands": _menu(code, GUEST_COMMANDS), **extra})
                self.api.call("setMyDescription", {"description": tr(code, "about"), **extra})
                self.api.call("setMyShortDescription", {"short_description": tr(code, "about.short"), **extra})
            for chat_id, code in self.languages.items():
                self._set_menu(chat_id, code)
        except ApiError as exc:
            if exc.status in (401, 404):
                raise ConfigError("Telegram rejected TELEGRAM_BOT_TOKEN: check it with @BotFather") from None
            print(f"warning: {exc}", flush=True)
        return name

    def run_forever(self, poll_seconds: int = 30, sleep=time.sleep) -> None:
        """Long-poll for updates until the process is stopped; an API error pauses 5 seconds, a bad update is logged and skipped."""
        # the poll must end before the HTTP timeout, otherwise every quiet period looks like a network failure
        timeout = max(1, min(poll_seconds, int(http_timeout()) - 5))
        offset = None
        last_error = ""
        while True:
            try:
                updates = self.api.call(
                    "getUpdates", {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]}
                )
                last_error = ""
            except ApiError as exc:
                if str(exc) != last_error:  # once per problem, not every 5 seconds
                    last_error = str(exc)
                    print(f"Telegram is not available, trying again: {exc}", flush=True)
                sleep(5)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    self.handle(update)
                except Exception as exc:  # one bad message must not stop the bot
                    print(f"error handling update {update.get('update_id')}: {exc}", flush=True)


def _menu(language: str, commands: tuple[str, ...] = COMMANDS) -> list[dict]:
    """The command menu in one language."""
    return [{"command": c, "description": tr(language, f"cmd.{c}")} for c in commands]


def _command(text: str) -> str:
    """`/status` of `/status@SomeBot now`."""
    return text.split()[0].split("@")[0].lower()


def _summary(result: RunResult, language: str, short: bool = False) -> str:
    """The closing message of a finished run."""
    text = tr(language, "run.done.short" if short else "run.done")
    if result.pii.total:
        text += tr(language, "run.masked", n=result.pii.total)
    if result.missing_inputs:
        text += tr(language, "run.missing", n=result.missing_inputs)
    return text
