"""Telegram front end: requirements arrive as a message or file, a menu and buttons steer the run, artifacts go back as files.

It adds no analysis of its own; it calls `run_pipeline` in a background thread and follows it through a `RunControl`.
Only chats on the allow-list can start a run, so a stranger cannot spend the owner's model quota; a guest reads the pages about the
project and nothing else. Masking happens inside
the pipeline before any model call. A button can repeat a step or cancel a run, never skip a gate or a blocker.
With TELEGRAM_TEST_HOSTS the generated tests of a finished run are executed against a site that the owner allowed, see `testrun`.
With TELEGRAM_PUBLISH=on a button also publishes the tasks to Jira and the cases to Qase as soon as their step is done.
Started from the CLI; the HTTP transport is injectable for tests. The first thing a chat does is choose its language: the texts are in `bot_texts`, and the agents write in it too."""

from __future__ import annotations

import io
import json
import os
import queue
import re
import threading
import time
import uuid
import zipfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from .agents import AGENTS, AgentSpec
from .autotests import MISSING_FILE
from .bot_about import document, pages
from .bot_texts import CHOOSE, DEFAULT, KEYS, LANGUAGES, localized, numbers, tr
from .connectors.errors import ApiError, ConfigError, NothingCreated
from .connectors.http import Transport, env, http_timeout, redact, urllib_transport
from .counts import count_rows
from .evidence import FOLDER, capture, capture_list, signed_in
from .gates import HumanEscalation
from .injection import LEAK_MARK, policy_from_env
from .md import sections
from .pii import mask_pii
from .pipeline import InjectionStop, NotRequirements, RunCancelled, RunControl, RunResult, run_pipeline
from .providers import LLMProvider, ProviderError
from .publish import publish_run
from .supervisor import RETURN, Decision
from .supervisor import mode_from_env as orchestrator_from_env
from .telegram_api import TelegramApi
from .testrun import SHOTS, credentials_needed, executed, run_tests

MAX_UPLOAD = 200_000  # bytes of requirements text we accept, checked on the reported size and on the downloaded bytes
MIN_TEXT = 20  # a shorter message is not a requirements document
DECISION_TIMEOUT = 3600  # seconds a run waits for a button before it is cancelled
QUESTIONS_TIMEOUT = 180  # seconds a run waits after the review for somebody who wants to answer its questions; then it goes on
PUBLISH_TIMEOUT = 3600  # seconds a run waits for the decision about Jira or Qase; then it goes on and creates nothing
ANSWERS_TIMEOUT = 900  # seconds it waits for the answers once a person has said that they come
MAX_PER_MINUTE = 20  # messages, commands and buttons served per chat in a minute when TELEGRAM_MAX_PER_MINUTE is unset
# Injection policy of the bot when TELEGRAM_ON_INJECTION is unset: anyone in a chat can send a file, so findings of medium
# severity stop the run too. R2T_ON_INJECTION is for the command line and never weakens the bot.
BOT_DEFAULT_POLICY = "strict"

COMMANDS = ("start", "about", "example", "status", "cancel", "language", "help")  # the menu next to the input field
GUEST_COMMANDS = ("start", "about", "language")  # the menu of everybody who is not on the allow-list
# The keyboard under the input field, by rows.
KEYBOARD = (("example", "status"), ("about", "language"), ("cancel", "help"))
GUEST_KEYBOARD = (("about", "language"),)
GUEST_PER_MINUTE = 15  # messages and buttons served per guest in a minute
GUESTS_PER_MINUTE = 90  # and of all guests together
LOGIN_TIMEOUT = 600  # seconds the tests wait for a user name and a password; then they start without them
PEOPLE_FILE = "bot-people.json"  # in the folder of the runs: user name of the allow-list -> chat id, set at the first message
LANGUAGE_FILE = "bot-languages.json"  # in the folder of the runs: chat id -> language, so a restart does not ask again
TEST_TIMEOUT = 600  # seconds for all tests of a run
MAX_TEST_PHOTOS = 3  # pictures of failed tests that go to the chat; the rest stays in the run folder
# Step after which something can be published, and where to.
PUBLISH_STEPS = {"tasks": "jira", "test-model": "qase"}
# Start buttons that end the run early, and the last agent of each: the autotests take most of the time and are not always needed.
SHORT_RUNS = {"cases": "test-model", "check": "review"}
DETAILS_WAIT = 240  # seconds the end of a run waits for the pictures of the single items
MAX_ARCHIVE = 45_000_000  # bytes; Telegram accepts files up to 50 MB from a bot
# Stops at brackets and quotes, so `[https://a.example](https://a.example)` gives two addresses, not one broken.
_URL = re.compile(r"https?://[^\s\[\]()<>\"'`]+")
# A question with buttons is sent again after a failure: without it the run could only end.
ASK_ATTEMPTS = 5
# How long after an unanswered question the values for signing in are still recognised and deleted (seconds).
LATE_LOGIN = 3600
MARKS = {"wait": "▫️", "run": "⏳", "done": "✅", "failed": "⚠️"}


def step_name(spec: AgentSpec, language: str) -> str:
    """The name of a step for the chat."""
    return tr(language, f"step.{spec.id}")


def step_caption(spec: AgentSpec, text: str, language: str, requirements: str = "") -> str:
    """The text under the file of a step: what it is and its numbers, counted by the program."""
    n = {what: numbers(language, value) for what, value in count_rows({spec.id: text}, requirements)}
    ready = tr(language, "verdict.ready" if n["Review verdict"] == "READY" else "verdict.stop")
    values = {
        "review": {"findings": n["Review findings"], "questions": n["Open questions"], "verdict": ready},
        "tasks": {"tasks": n["Tasks"]},
        "test-model": {"cases": n["Test cases"], "covered": n["Requirements covered"]},
        "autotests": {"files": n["Test files"], "missing": n["Missing inputs"]},
        "autotests-review": {"issues": n["Autotest review issues"], "trace": n["Traceability of test cases"]},
    }.get(spec.id)
    note = tr(language, f"note.{spec.id}")
    return f"{note}\n{tr(language, f'facts.{spec.id}', **values)}" if values else note


# "Q-3", "F-1", "вопрос 3", "question 3", or a number that opens a line or a sentence with a mark or a yes / no after it: "3. yes", "1 no".
# Any other number is a part of the answer: "3 attempts", "2.5 percent".
_ANSWERED = re.compile(
    r"\b([QF])-?(\d+)|(?:вопрос\w*|question)\s*№?\s*(\d+)|(?:^|[.;!?]\s+)(\d+)(?=\s*[.):](?!\d)|\s*-\s|\s+(?:да|нет|yes|no)\b)",
    re.IGNORECASE | re.MULTILINE,
)
_SHORT_ANSWER = 4  # words: "yes" says nothing without its question


def clarifications(questions: str, answers: str, language: str) -> str:
    """The section that adds the answers to the requirements. It repeats only the questions the answers refer to,
    because "Q-1: yes" means nothing alone and the other questions are not requirements."""
    named = {f"{(m[1] or 'Q').upper()}-{m[2] or m[3] or m[4]}" for m in _ANSWERED.finditer(answers)}
    lines = [line for line in questions.splitlines() if (m := re.match(r"- ([QF]-\d+)\b", line)) and m[1] in named]
    if not lines and (len(answers.split()) < _SHORT_ANSWER or answers.lstrip()[:1].isdigit()):  # nor does "3 attempts, then a lock"
        lines = questions.splitlines()
    out = [tr(language, "answers.section")]
    if lines:
        out.append(tr(language, "answers.questions") + "\n" + "\n".join(lines))
    return "\n\n".join([*out, tr(language, "answers.answers") + "\n" + answers.strip()])


def questions_from(review: str, language: str) -> str:
    """What a person has to answer after a blocker: the `[blocker]` findings and the open questions of a review."""
    parts = sections(review)
    blockers = [ln.strip() for ln in parts.get("findings", "").splitlines() if "[blocker]" in ln.lower()]
    questions = parts.get("open questions", "").strip()
    text = ""
    if blockers:
        text += tr(language, "blockers") + "\n" + "\n".join(blockers)
    if questions:
        text += ("\n\n" if text else "") + tr(language, "questions") + "\n" + questions
    return text


class Answered(RunCancelled):
    """A person answered the questions of the review: this run ends and a new one starts with the answers in the requirements."""

    def __init__(self, step: str, answers: str) -> None:
        super().__init__(step, "started again with the answers of a person")
        self.answers = answers


@dataclass
class Session:
    """One requirements document in one chat, from its arrival to the end of its run."""

    chat_id: int
    parts: list[tuple[str, str]]  # (what the chat sees, text): a file, a message or a link, in the order of arrival
    language: str = DEFAULT  # of the messages
    is_example: bool = False  # the example is replaced by the first own message, not extended by it
    file_language: str = DEFAULT  # of the files, set at the start: the agents of a run write in one language to its end
    menu_id: int | None = None  # the message with the start buttons; there is only one at a time
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    by_step: bool = False  # wait for a button after every step
    test_url: str = ""  # allowed site of the requirements; its tests are executed at the end
    publish: bool = False  # create the tasks and cases without asking at each of them
    ask_publish: bool = False  # ask after the step of each of them; the step-by-step mode has its own question
    declined: set[str] = field(default_factory=set)  # targets a person said no to; the end of the run does not offer them again
    stop_after: str | None = None  # the last agent of a short run
    questions: str = ""  # what the review of this run asked
    answered: bool = False  # the questions of the review were answered once; they do not hold up the run again
    before: "Session | None" = None  # the run whose questions were answered, to ask again when the answers are refused
    answering: bool = False  # the next text message of the chat brings the answers
    answers: queue.Queue = field(default_factory=queue.Queue)
    thread: threading.Thread | None = None  # set when the run has started
    cancelled: threading.Event = field(default_factory=threading.Event)
    waiting: str = ""  # token of the question that is open now; a button with another token is out of date
    asked: str = ""  # the step the open question is about
    decisions: queue.Queue = field(default_factory=queue.Queue)
    login: tuple[str, ...] = ()  # names of the values the tests wait for; the next message of the chat brings them
    login_answer: queue.Queue = field(default_factory=queue.Queue)  # the values themselves, never stored anywhere else
    marks: dict[str, str] = field(default_factory=lambda: {a.id: "wait" for a in AGENTS})
    progress_id: int | None = None  # the message that is edited as the run goes on
    buried: bool = False  # something was sent below the progress message, so the next change sends it anew
    details: threading.Thread | None = None  # takes the pictures of the single items
    created: dict[str, int] = field(default_factory=dict)  # target -> how many items this run created there
    broken_off: dict[str, int] = field(default_factory=dict)  # target -> confirmed items of a write that did not finish; more may exist
    run_dir: Path | None = None  # of a finished run whose results can still be published

    @property
    def requirements(self) -> str:
        """All parts as one document."""
        return "\n\n".join(text for _, text in self.parts)

    def only_links(self) -> bool:
        """True while there is nothing to review yet, for example only the address of a site."""
        return len(_URL.sub("", self.requirements).strip()) < MIN_TEXT

    def steps(self) -> tuple[AgentSpec, ...]:
        """The agents of this run, in order."""
        ids = [a.id for a in AGENTS]
        return tuple(AGENTS[: ids.index(self.stop_after) + 1 if self.stop_after else len(ids)])

    def progress(self) -> str:
        """The list of steps with their state."""
        lines = []
        for a in self.steps():
            lines.append(f"{MARKS[self.marks[a.id]]} {step_name(a, self.language)}")
            target = PUBLISH_STEPS.get(a.id, "")
            if target and (self.publish or target in self.marks):
                lines.append(f"{MARKS[self.marks.get(target, 'wait')]} {tr(self.language, f'step.{target}')}")
        if self.test_url:
            lines.append(f"{MARKS[self.marks.get('tests', 'wait')]} {tr(self.language, 'step.tests')}")
        if "details" in self.marks:
            lines.append(f"{MARKS[self.marks['details']]} {tr(self.language, 'step.details')}")
        return tr(self.language, "progress") + "\n\n" + "\n".join(lines)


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


def _limit_from_env() -> int:
    """TELEGRAM_MAX_PER_MINUTE, or the default when unset. Raises ConfigError for anything but a whole number."""
    value = os.environ.get("TELEGRAM_MAX_PER_MINUTE", "").strip()
    try:
        return int(value) if value else MAX_PER_MINUTE
    except ValueError:
        raise ConfigError("TELEGRAM_MAX_PER_MINUTE must be a whole number, 1 or more") from None


def _publish_from_env() -> bool:
    """TELEGRAM_PUBLISH: `on` or `off` (default). Raises ConfigError for anything else."""
    value = os.environ.get("TELEGRAM_PUBLISH", "").strip().lower() or "off"
    if value not in ("on", "off"):
        raise ConfigError("TELEGRAM_PUBLISH must be on or off")
    return value == "on"


def _hosts_from_env() -> frozenset[str]:
    """TELEGRAM_TEST_HOSTS: host names, comma-separated, on which the bot may run generated tests; empty = never."""
    hosts = frozenset(h.strip().lower() for h in os.environ.get("TELEGRAM_TEST_HOSTS", "").split(",") if h.strip())
    if bad := [h for h in hosts if not re.fullmatch(r"[a-z0-9.-]+", h)]:
        raise ConfigError(f"TELEGRAM_TEST_HOSTS: {bad[0]!r} is not a host name such as shop.example.com")
    return hosts


def _people_from_env() -> tuple[set[int], frozenset[str]]:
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


def tested_site(text: str, hosts: frozenset[str]) -> str:
    """The first https address in the requirements whose host the owner allowed, without its path; empty when there is none."""
    for url in _URL.findall(text):
        try:
            parts = urlparse(url.rstrip(".,;:"))
        except ValueError:  # not an address after all
            continue
        if parts.scheme == "https" and parts.netloc.lower() in hosts:
            return f"https://{parts.netloc.lower()}/"
    return ""


class ChatControl(RunControl):
    """Connects a pipeline run with its chat: progress, files after each step, and the buttons. Runs in the run's thread."""

    def __init__(self, bot: "Bot", session: Session) -> None:
        self.bot, self.session = bot, session

    def tr(self, key: str, **values: object) -> str:
        """A text in the language of the chat."""
        return tr(self.session.language, key, **values)

    def name(self, spec: AgentSpec) -> str:
        """The name of a step in the language of the chat."""
        return step_name(spec, self.session.language)

    def _check_cancelled(self, spec: AgentSpec) -> None:
        """End the run if a person asked for it."""
        if self.session.cancelled.is_set():
            raise RunCancelled(spec.id, "cancelled by a person")

    def before_step(self, spec: AgentSpec) -> None:
        """Mark the step as running."""
        self._check_cancelled(spec)
        if spec.id == "review":  # a repeated review asks its own questions
            self.session.questions = ""
        self.session.marks[spec.id] = "run"
        self.bot.show_progress(self.session)

    def after_step(self, spec: AgentSpec, path: Path) -> bool:
        """Send the files of the step; in the step-by-step mode wait for the next button."""
        self.session.marks[spec.id] = "done"
        self.bot.show_progress(self.session)
        self.bot.send_step(self.session, spec, path)
        self.bot.show_progress(self.session)
        self._check_cancelled(spec)
        steps = self.session.steps()
        following = steps[steps.index(spec) + 1:]
        ask = spec.id == "review" and self._has_questions(path)
        can_publish = self.bot.publish and spec.id in PUBLISH_STEPS
        decision = ""
        if self.session.by_step and following:
            choices = [(self.tr(f"btn.{action}"), action) for action in ("next", "rest", "retry")]
            if ask:
                choices.append((self.tr("btn.answer"), "answer"))
            if can_publish:
                choices.insert(0, (self.tr(f"btn.publish.{PUBLISH_STEPS[spec.id]}"), "publish"))
            decision = self._ask(spec, self.tr("ask.next", step=self.name(spec), following=self.name(following[0])), choices)
            if decision == "retry":
                return True
        elif ask and following and not self.session.answered:
            decision = self._ask_questions(spec)
        elif can_publish and self.session.ask_publish:
            decision = self._ask_publish(spec)
        if decision == "answer":
            self._take_answers(spec)
        if can_publish and (self.session.publish or decision == "publish"):
            self.bot.publish_step(self.session, spec, path.parent)
        if spec.id == list(PUBLISH_STEPS)[-1]:  # both lists are done: the single items can wait for nobody
            self.bot.start_details(self.session, path.parent)
        return False

    def _has_questions(self, path: Path) -> bool:
        """Remember the open questions of the review; False when it asked nothing."""
        content = path.read_text(encoding="utf-8")
        if dict(count_rows({"review": content}))["Open questions"] != "0":
            self.session.questions = sections(content).get("open questions", "").strip()
        return bool(self.session.questions)

    def _ask_publish(self, spec: AgentSpec) -> str:
        """Ask whether to create the items of this step in Jira or Qase. The next step starts after the decision."""
        target = PUBLISH_STEPS[spec.id]
        choices = [(self.tr(f"btn.publish.{target}"), "publish"), (self.tr("btn.skip"), "skip")]
        decision = self._ask(spec, self.tr(f"ask.{target}"), choices, timeout=self.bot.publish_timeout, otherwise="next")
        if decision == "skip":
            self.session.declined.add(target)
        return decision

    def _ask_questions(self, spec: AgentSpec) -> str:
        """Show the questions of the review. The run waits a short time and then goes on, so nobody has to be there."""
        minutes = max(1, int(self.bot.questions_timeout // 60))
        text = self.tr("ask.questions", minutes=minutes, questions=self.session.questions[:3000])
        decision = self._ask(spec, text, [(self.tr("btn.go"), "next"), (self.tr("btn.answer"), "answer")],
                             timeout=self.bot.questions_timeout, otherwise="silence")
        if decision == "silence":  # somebody may still be writing: say that the questions are closed
            self.bot._say_quietly(self.session.chat_id, self.tr("answers.none"))
        return decision

    def _take_answers(self, spec: AgentSpec) -> None:
        """Wait for the message with the answers and start again with them. Without an answer the run goes on."""
        session = self.session
        try:
            if session.answers.empty():  # not when the person has already written them instead of pressing the button
                self.bot._say_quietly(session.chat_id, self.tr("answers.send"))
            text = session.answers.get(timeout=self.bot.answers_timeout)
        except queue.Empty:
            with self.bot.lock:  # an answer of the last moment still counts, a later one is not accepted
                session.answering = False
                text = "" if session.answers.empty() else session.answers.get_nowait()
        self._check_cancelled(spec)
        if text:
            raise Answered(spec.id, text)
        self.bot._say_quietly(session.chat_id, self.tr("answers.none"))

    def decided(self, spec: AgentSpec, decision: Decision) -> None:
        """Tell the chat when the AI orchestrator sent an answer back."""
        if decision.decision == RETURN and decision.attempt == 1:
            self.bot._say_quietly(self.session.chat_id, self.tr("orchestrator.returned", step=self.name(spec), remarks=redact(decision.remarks())[:1500]))

    def step_failed(self, spec: AgentSpec, error: Exception) -> bool:
        """Offer to repeat a step after a model failure or an answer that the gate refused twice."""
        self._check_cancelled(spec)
        self.session.marks[spec.id] = "failed"
        self.bot.show_progress(self.session)
        text = self.tr("step.failed", step=self.name(spec), error=redact(str(error)))
        return self._ask(spec, text, [(self.tr("btn.retry"), "retry")]) == "retry"

    def _ask(self, spec: AgentSpec, text: str, choices: list[tuple[str, str]], timeout: float = 0, otherwise: str = "") -> str:
        """Show buttons and block until one is pressed. Raises `RunCancelled` on a cancel or after `DECISION_TIMEOUT`.

        With `otherwise` a question without an answer within `timeout` is taken as this choice instead."""
        session = self.session
        token = uuid.uuid4().hex[:8]
        message_id = None
        with self.bot.lock:
            session.waiting, session.asked = token, spec.id
        try:
            rows = [[(label, f"{action}:{session.id}:{token}")] for label, action in choices]
            for attempt in range(1, ASK_ATTEMPTS + 1):
                try:
                    message_id = self.bot.say(session.chat_id, text, [*rows, [(self.tr("key.cancel"), f"cancel:{session.id}")]])
                    break
                except ApiError:
                    if attempt == ASK_ATTEMPTS:
                        raise
                    session.cancelled.wait(self.bot.ask_pause * attempt)
                    self._check_cancelled(spec)
            self._check_cancelled(spec)  # a cancel that arrived just before `waiting` was set
            try:
                decision = session.decisions.get(timeout=timeout or self.bot.decision_timeout)
            except queue.Empty:
                with self.bot.lock:  # closed before the next request to Telegram: a late press must not answer the next question
                    session.waiting = ""
                    decision = "" if session.decisions.empty() else session.decisions.get_nowait()
            if not decision:
                if not otherwise:
                    raise RunCancelled(spec.id, "no answer from a person in time")
                self.bot._drop_buttons(session.chat_id, message_id)
                self._check_cancelled(spec)
                return otherwise
        finally:
            with self.bot.lock:
                session.waiting = ""
        self._check_cancelled(spec)
        if decision == "rest":
            session.by_step = False
        return decision


class Bot:
    """Long-polling bot. The polling thread answers commands and buttons, one background thread runs the pipeline."""

    def __init__(self, api: TelegramApi, provider: LLMProvider, allowed_chats: set[int], out_dir: str | Path = "runs",
                 per_minute: int = MAX_PER_MINUTE, publish: bool = False,
                 test_hosts: frozenset[str] = frozenset(), languages: dict[int, str] | None = None,
                 allowed_names: frozenset[str] = frozenset()) -> None:
        if not allowed_chats and not allowed_names:
            raise ConfigError("TELEGRAM_ALLOWED_CHATS is empty: refusing to serve everyone with your model")
        self.api, self.provider, self.allowed, self.out_dir = api, provider, set(allowed_chats), Path(out_dir)
        self.names = allowed_names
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
        allowed, names = _people_from_env()
        return cls(TelegramApi(token, transport), provider, allowed, allowed_names=names, per_minute=_limit_from_env(),
                   publish=_publish_from_env(), test_hosts=_hosts_from_env())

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

    def tr(self, chat_id: int, key: str, **values: object) -> str:
        """A text in the language of this chat."""
        return tr(self.languages.get(chat_id, DEFAULT), key, **values)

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

    def say(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None, quiet: bool = False,
            keys: bool = False) -> int | None:
        """Send a masked plain-text message with optional rows of (label, callback data) buttons, or with the keyboard under the input
        field (`keys`): Telegram accepts one of the two in a message. Returns the message id."""
        params: dict = {"chat_id": chat_id, "text": mask_pii(text)[0][:4000], "link_preview_options": {"is_disabled": True}}
        if buttons:
            params["reply_markup"] = _keyboard(buttons)
        elif keys:
            params["reply_markup"] = _keys(self.languages.get(chat_id, DEFAULT), KEYBOARD, "key.hint")
        if quiet:
            params["disable_notification"] = True
        self._bury(chat_id)
        sent = self.api.call("sendMessage", params)
        return sent.get("message_id") if isinstance(sent, dict) else None

    def _bury(self, chat_id: int) -> None:
        """Remember that a new message stands below the progress message of the chat."""
        session = self.sessions.get(chat_id)
        if session:
            session.buried = True

    def show_progress(self, session: Session) -> None:
        """Create or edit the progress message; when something was sent below it, move it to the end of the chat.

        A failure here never stops the run."""
        buttons = [[(tr(session.language, "btn.cancel"), f"cancel:{session.id}")]]
        try:
            if session.buried:
                self._drop_progress(session)
            if session.progress_id is None:
                session.progress_id = self.say(session.chat_id, session.progress(), buttons, quiet=True)
                session.buried = False
            else:
                self.api.call("editMessageText", {
                    "chat_id": session.chat_id, "message_id": session.progress_id, "text": session.progress(),
                    "reply_markup": _keyboard(buttons),
                })
        except ApiError as exc:
            print(f"progress message failed: {exc}", flush=True)

    def _drop_progress(self, session: Session) -> None:
        """Delete the progress message, or only its buttons when Telegram refuses."""
        old, session.progress_id = session.progress_id, None
        if old is None:
            return
        try:
            self.api.call("deleteMessage", {"chat_id": session.chat_id, "message_id": old})
        except ApiError:
            self._drop_buttons(session.chat_id, old)

    def _drop_buttons(self, chat_id: int, message_id: int | None) -> None:
        """Remove the buttons of a message that needs no more answers. Cosmetic, so a failure is ignored."""
        if message_id is None:
            return
        try:
            self.api.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id})
        except ApiError:
            pass

    def send_masked(self, chat_id: int, name: str, data: bytes, caption: str = "") -> None:
        """Send a text artifact after masking personal data and secrets again, so a model echo cannot leak them."""
        self._bury(chat_id)
        self.api.send_document(chat_id, name, mask_pii(data.decode("utf-8", "replace"))[0].encode(), mask_pii(caption)[0])

    def send_text(self, session: Session, name: str, text: str, caption: str) -> None:
        """Send a file of the run with its fixed headings in the language of the run; the file on the disk stays as it is."""
        self.send_masked(session.chat_id, name, localized(session.file_language, text).encode(), caption)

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

    def _say_quietly(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None) -> None:
        """`say` for a background thread: a Telegram failure is logged instead of raised."""
        try:
            self.say(chat_id, text, buttons)
        except ApiError as exc:
            print(f"message failed: {exc}", flush=True)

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
        if not text or text.startswith("/") or not (more or len(text) >= MIN_TEXT or _URL.search(text)):
            return None
        return "" if _URL.sub("", text).strip() else "link", text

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
        if text and not text.startswith("/") and self._on_answers(chat_id, text):
            return
        if chat_id not in self.languages:
            self.held.setdefault(chat_id, []).append(message)
            self.ask_language(chat_id)
        elif text.startswith("/"):
            self._on_command(chat_id, _command(text))
        else:
            self._on_requirements(chat_id, message)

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
            if asked:  # written at once, without the button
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

        Nothing a guest sends is stored, downloaded or shown to the model. Groups and everything over the limits get no answer."""
        if message.get("chat", {}).get("type") != "private":
            return
        if len(self.guest_limit.seen) > 1000:
            self.guest_limit.seen.clear()
            self.guest_limit.warned.clear()
        if not self.guest_limit.allow(chat_id)[0] or not self.all_guests.allow(0)[0]:
            return
        action, _, rest = ((query or {}).get("data") or "").partition(":")
        text = (message.get("text") or "").strip() if not query else ""
        if action == "about":
            self.show_about(chat_id, rest, message.get("message_id"))
        elif action == "lang" and rest in LANGUAGES:
            self._drop_buttons(chat_id, message.get("message_id"))
            self.api.call("sendMessage", {
                "chat_id": chat_id, "text": tr(rest, "guest", chat=chat_id), "reply_markup": _keys(rest, GUEST_KEYBOARD, "key.hint.guest"),
            })
        elif KEYS.get(text) == "/about":  # the label tells the language, nothing about the guest has to be remembered
            self.show_about(chat_id, next(code for code in LANGUAGES if tr(code, "key.about") == text))
        else:
            self.ask_language(chat_id)
        if query:
            self._answer(query)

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

    def _show(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]], message_id: int | None) -> None:
        """Put a text of the program, never of a person or a model, in place of a message, or send it when that is not possible."""
        params = {"chat_id": chat_id, "text": text, "reply_markup": _keyboard(buttons)}
        if message_id is not None:
            try:
                self.api.call("editMessageText", {**params, "message_id": message_id})
                return
            except ApiError as exc:
                if "not modified" in str(exc):  # the same button twice
                    return
        self._bury(chat_id)
        self.api.call("sendMessage", params)

    def _answer(self, query: dict, note: str = "") -> None:
        """Tell Telegram that a button was handled. It accepts this only for a short time, so a failure is ignored."""
        try:
            self.api.call("answerCallbackQuery", {"callback_query_id": query.get("id"), "text": note})
        except ApiError:
            pass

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
            buttons = [self._answer_row(session.before)] if session.before else None
        except HumanEscalation as exc:
            text = self._explain_stop(session, exc)
            buttons = [[(tr(session.language, f"btn.{action}"), f"{action}:{session.id}")] for action in ("fix", "stop")]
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

    def _answer_row(self, session: Session) -> list[tuple[str, str]]:
        """The button that answers the questions of a run that has ended. The run is kept until new requirements come."""
        self.ended[session.chat_id] = session
        return [(tr(session.language, "btn.answer"), f"answer:{session.id}")]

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


def _keys(language: str, rows: tuple[tuple[str, ...], ...], hint: str) -> dict:
    """The keyboard under the input field; the person can fold it with the icon next to the field."""
    return {
        "keyboard": [[{"text": tr(language, f"key.{key}")} for key in row] for row in rows],
        "resize_keyboard": True, "input_field_placeholder": tr(language, hint),
    }


def _keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    """An inline keyboard from rows of (label, callback data)."""
    return {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row] for row in rows]}


def _summary(result: RunResult, language: str, short: bool = False) -> str:
    """The closing message of a finished run."""
    text = tr(language, "run.done.short" if short else "run.done")
    if result.pii.total:
        text += tr(language, "run.masked", n=result.pii.total)
    if result.missing_inputs:
        text += tr(language, "run.missing", n=result.missing_inputs)
    return text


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
