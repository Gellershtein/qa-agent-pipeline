"""Telegram front end: requirements arrive as a message or file, a menu and buttons steer the run, artifacts go back as files.

It adds no analysis of its own; it calls `run_pipeline` in a background thread and follows it through a `RunControl`.
Only chats on the allow-list are served, so a stranger cannot spend the owner's model quota, and masking happens inside
the pipeline before any model call. A button can repeat a step or cancel a run, never skip a gate or a blocker.
With TELEGRAM_TEST_HOSTS the generated tests of a finished run are executed against a site that the owner allowed, see `testrun`.
With TELEGRAM_PUBLISH=on a button also publishes the tasks to Jira and the cases to Qase as soon as their step is done.
Started from the CLI; the HTTP transport is injectable for tests. The texts for people are in Russian."""

from __future__ import annotations

import io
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
from .connectors.errors import ApiError, ConfigError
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
from .telegram_api import TelegramApi
from .testrun import SHOTS, run_tests, settings_from_env

MAX_UPLOAD = 200_000  # bytes of requirements text we accept, checked on the reported size and on the downloaded bytes
MIN_TEXT = 20  # a shorter message is not a requirements document
DECISION_TIMEOUT = 3600  # seconds a run waits for a button before it is cancelled
MAX_PER_MINUTE = 20  # messages, commands and buttons served per chat in a minute when TELEGRAM_MAX_PER_MINUTE is unset
# Injection policy of the bot when TELEGRAM_ON_INJECTION is unset: anyone in a chat can send a file, so findings of medium
# severity stop the run too. R2T_ON_INJECTION is for the command line and never weakens the bot.
BOT_DEFAULT_POLICY = "strict"

# The command menu that Telegram shows next to the input field.
COMMANDS = (
    ("start", "Что умеет бот"),
    ("example", "Пример требований"),
    ("status", "Как идёт прогон"),
    ("cancel", "Отменить прогон"),
    ("help", "Как пользоваться"),
)
# Shown by Telegram in an empty chat (at most 512 characters) and in the profile of the bot (at most 120).
ABOUT = (
    "Помощник тестировщика: из требований к сайту, приложению или API делает готовый набор для тестирования.\n\n"
    "Проверит требования и найдёт пробелы, составит задачи, тест-кейсы и автотесты, в конце пришлёт отчёт.\n\n"
    "Нажмите «Старт», чтобы начать."
)
ABOUT_SHORT = "Из требований к программе: ревью, задачи, тест-кейсы, автотесты и отчёт."
WELCOME = (
    "👋 Привет! Я помощник тестировщика: превращаю требования в готовый набор для тестирования.\n\n"
    "Зачем это нужно: пробелы и противоречия в требованиях видны до разработки, а тест-кейсы не приходится писать с нуля.\n\n"
    "Что вы получите:\n"
    "🔍 ревью требований с вопросами\n"
    "📋 задачи по найденным замечаниям\n"
    "🧪 тест-кейсы со связью с требованиями\n"
    "🤖 заготовки автотестов на pytest и их ревью\n"
    "📊 отчёт о покрытии\n\n"
    "{publish}\n\n"
    "📤 Чтобы начать, пришлите требования сообщением или файлом .md / .txt. Нет своих под рукой? Возьмите пример.\n\n"
    "Подробнее: /help"
)
HELP = (
    "Пришлите требования сообщением или файлом .md / .txt (до 200 КБ). Можно частями: файл, пояснение, адрес сайта. "
    "Я соберу их в один документ.\n\n"
    "Я проверю их, составлю задачи, тест-модель с тест-кейсами, автотесты и отчёт. Файлы присылаю после каждого шага.\n"
    "Если в требованиях есть блокер, остановлюсь и задам вопросы.\n\n"
    "Сайт я не открываю: его адрес попадёт в тест-кейсы и автотесты.\n"
    "Персональные данные и секреты маскируются до обращения к модели.\n"
    "{tests}\n"
    "{publish}\n\n"
    "/example - пример требований\n/status - как идёт прогон\n/cancel - отменить прогон"
)
PUBLISH_OFF = "В Jira и Qase ничего не публикуется."
PUBLISH_ON = "В Jira и Qase задачи и кейсы попадают только по вашей кнопке, снимок списка пришлю сразу."
TESTS_OFF = "Автотесты не запускаются."
TESTS_ON = "Автотесты запускаются в браузере только на разрешённых сайтах: "
TEST_STEP = "Запуск автотестов в браузере"
TEST_TIMEOUT = 600  # seconds for all tests of a run
MAX_TEST_PHOTOS = 3  # pictures of failed tests that go to the chat; the rest stays in the run folder
SEND_GUIDE = "Пришлите требования текстом (от 20 символов) или файлом .md / .txt до 200 КБ."
REFUSAL = (
    "Не принято. Я работаю только с требованиями к программам: сайту, приложению, API. "
    "Просьбы, вопросы, инструкции и команды не выполняю.\n\nПример подходящего текста: /example"
)
EXAMPLE = """# Item quantity in an order

R-1. The quantity of one item in an order is a whole number from 1 to 20, both bounds included.
R-2. A new item is added to the order with quantity 1.
R-3. When the user enters a fraction, text, an empty value or a number outside the range 1 to 20, the previous quantity stays and the page shows "Quantity must be a whole number from 1 to 20".
R-4. The line total of an item is its unit price multiplied by its quantity. The order total is the sum of all line totals. Both are shown in dollars with two decimals.
R-5. After every accepted change of quantity the page shows the new line total and the new order total without a reload.
"""
# What a person reads instead of an agent id.
STEP_NAMES = {
    "review": "Ревью требований",
    "tasks": "Задачи",
    "test-model": "Тест-модель и тест-кейсы",
    "autotests": "Автотесты",
    "autotests-review": "Ревью автотестов",
    "report": "Отчёт",
}
# Step after which something can be published: (target, name in the list of steps, button, caption of the picture).
PUBLISH_STEPS = {
    "tasks": ("jira", "Задачи в Jira", "📌 Завести задачи в Jira", "Задачи в Jira"),
    "test-model": ("qase", "Кейсы в Qase", "📌 Завести кейсы в Qase", "Кейсы в Qase"),
}
# What the file of a step is, shown under it together with the numbers of `step_caption`.
STEP_NOTES = {
    "review": "🔍 Ревью требований: что неясно, чего не хватает и что противоречит друг другу.",
    "tasks": "📋 Задачи по замечаниям ревью: что уточнить или исправить в требованиях.",
    "test-model": "🧪 Тест-модель: тест-кейсы с шагами, ожидаемым результатом и связью с требованиями.",
    "autotests": "🤖 Автотесты на pytest, по файлу на тест-кейс.",
    "autotests-review": "🧐 Ревью автотестов: второй агент сверил код с тест-кейсами.",
    "report": "📊 Отчёт: итог прогона, покрытие, риски и следующие шаги.",
}
DETAILS_STEP = "Подробные снимки карточек"
DETAILS_WAIT = 240  # seconds the end of a run waits for the pictures of the single items
MAX_ARCHIVE = 45_000_000  # bytes; Telegram accepts files up to 50 MB from a bot
_URL = re.compile(r"https?://\S+")
MARKS = {"wait": "▫️", "run": "⏳", "done": "✅", "failed": "⚠️"}


def step_name(spec: AgentSpec) -> str:
    """The name of a step for the chat; the id when a new agent has no name yet."""
    return STEP_NAMES.get(spec.id, spec.id)


def step_caption(spec: AgentSpec, text: str) -> str:
    """The text under the file of a step: what it is and its numbers, counted by the program."""
    n = dict(count_rows({spec.id: text}))
    for word, name in (("blocker", "блокеров"), ("major", "серьёзных"), ("minor", "мелких"), ("high", "важных"), ("medium", "средних"),
                       ("low", "мелких"), ("covered", "полностью"), ("partial", "частично"), ("missing", "нет")):
        for key in ("Review findings", "Autotest review issues", "Traceability of test cases"):
            n[key] = re.sub(rf"\b{word}\b", name, n[key])
    ready = "можно продолжать" if n["Review verdict"] == "READY" else "нужны ответы человека"
    facts = {
        "review": f"Замечаний: {n['Review findings']}, вопросов: {n['Open questions']}. Вердикт: {ready}.",
        "tasks": f"Задач: {n['Tasks']}.",
        "test-model": f"Кейсов: {n['Test cases']}. Покрыто требований: {n['Requirements covered'].replace(' of ', ' из ')}.",
        "autotests": f"Файлов: {n['Test files']}. Не хватает данных: {n['Missing inputs']}.",
        "autotests-review": f"Замечаний: {n['Autotest review issues']}. Шаги кейсов в коде: {n['Traceability of test cases']}.",
    }
    return "\n".join(line for line in (STEP_NOTES.get(spec.id, ""), facts.get(spec.id, "")) if line)


def questions_from(review: str) -> str:
    """What a person has to answer after a blocker: the `[blocker]` findings and the open questions of a review."""
    parts = sections(review)
    blockers = [ln.strip() for ln in parts.get("findings", "").splitlines() if "[blocker]" in ln.lower()]
    questions = parts.get("open questions", "").strip()
    text = ""
    if blockers:
        text += "Блокеры:\n" + "\n".join(blockers)
    if questions:
        text += ("\n\n" if text else "") + "Вопросы:\n" + questions
    return text


@dataclass
class Session:
    """One requirements document in one chat, from its arrival to the end of its run."""

    chat_id: int
    parts: list[tuple[str, str]]  # (what the chat sees, text): a file, a message or a link, in the order of arrival
    is_example: bool = False  # the example is replaced by the first own message, not extended by it
    menu_id: int | None = None  # the message with the start buttons; there is only one at a time
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    by_step: bool = False  # wait for a button after every step
    test_url: str = ""  # allowed site of the requirements; its tests are executed at the end
    publish: bool = False  # create the tasks and cases without asking at each of them
    thread: threading.Thread | None = None  # set when the run has started
    cancelled: threading.Event = field(default_factory=threading.Event)
    waiting: str = ""  # token of the question that is open now; a button with another token is out of date
    decisions: queue.Queue = field(default_factory=queue.Queue)
    marks: dict[str, str] = field(default_factory=lambda: {a.id: "wait" for a in AGENTS})
    progress_id: int | None = None  # the message that is edited as the run goes on
    buried: bool = False  # something was sent below the progress message, so the next change sends it anew
    details: threading.Thread | None = None  # takes the pictures of the single items

    @property
    def requirements(self) -> str:
        """All parts as one document."""
        return "\n\n".join(text for _, text in self.parts)

    def only_links(self) -> bool:
        """True while there is nothing to review yet, for example only the address of a site."""
        return len(_URL.sub("", self.requirements).strip()) < MIN_TEXT

    def progress(self) -> str:
        """The list of steps with their state."""
        lines = []
        for a in AGENTS:
            lines.append(f"{MARKS[self.marks[a.id]]} {step_name(a)}")
            target, name, *_ = PUBLISH_STEPS.get(a.id, ("", ""))
            if target and (self.publish or target in self.marks):
                lines.append(f"{MARKS[self.marks.get(target, 'wait')]} {name}")
        if self.test_url:
            lines.append(f"{MARKS[self.marks.get('tests', 'wait')]} {TEST_STEP}")
        if "details" in self.marks:
            lines.append(f"{MARKS[self.marks['details']]} {DETAILS_STEP}")
        return "Прогон\n\n" + "\n".join(lines)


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


def tested_site(text: str, hosts: frozenset[str]) -> str:
    """The first https address in the requirements whose host the owner allowed, without its path; empty when there is none."""
    for url in _URL.findall(text):
        parts = urlparse(url.rstrip(".,;:)>]\"'"))
        if parts.scheme == "https" and parts.netloc.lower() in hosts:
            return f"https://{parts.netloc.lower()}/"
    return ""


class ChatControl(RunControl):
    """Connects a pipeline run with its chat: progress, files after each step, and the buttons. Runs in the run's thread."""

    def __init__(self, bot: "Bot", session: Session) -> None:
        self.bot, self.session = bot, session

    def _check_cancelled(self, spec: AgentSpec) -> None:
        """End the run if a person asked for it."""
        if self.session.cancelled.is_set():
            raise RunCancelled(spec.id, "cancelled by a person")

    def before_step(self, spec: AgentSpec) -> None:
        """Mark the step as running."""
        self._check_cancelled(spec)
        self.session.marks[spec.id] = "run"
        self.bot.show_progress(self.session)

    def after_step(self, spec: AgentSpec, path: Path) -> bool:
        """Send the files of the step; in the step-by-step mode wait for the next button."""
        self.session.marks[spec.id] = "done"
        self.bot.show_progress(self.session)
        self.bot.send_step(self.session, spec, path)
        self.bot.show_progress(self.session)
        self._check_cancelled(spec)
        following = AGENTS[AGENTS.index(spec) + 1:]
        can_publish = self.bot.publish and spec.id in PUBLISH_STEPS
        decision = ""
        if self.session.by_step and following:
            choices = [("▶️ Дальше", "next"), ("⏩ Всё до конца", "rest"), ("🔁 Повторить шаг", "retry")]
            if can_publish:
                choices.insert(0, (PUBLISH_STEPS[spec.id][2], "publish"))
            decision = self._ask(spec, f"Готово: {step_name(spec)}. Дальше: {step_name(following[0])}.", choices)
            if decision == "retry":
                return True
        if can_publish and (self.session.publish or decision == "publish"):
            self.bot.publish_step(self.session, spec, path.parent)
        if spec.id == list(PUBLISH_STEPS)[-1]:  # both lists are done: the single items can wait for nobody
            self.bot.start_details(self.session, path.parent)
        return False

    def step_failed(self, spec: AgentSpec, error: Exception) -> bool:
        """Offer to repeat a step after a model failure or an answer that the gate refused twice."""
        self._check_cancelled(spec)
        self.session.marks[spec.id] = "failed"
        self.bot.show_progress(self.session)
        return self._ask(spec, f"Шаг «{step_name(spec)}» не удался: {redact(str(error))}", [("🔁 Повторить шаг", "retry")]) == "retry"

    def _ask(self, spec: AgentSpec, text: str, choices: list[tuple[str, str]]) -> str:
        """Show buttons and block until one is pressed. Raises `RunCancelled` on a cancel or after `DECISION_TIMEOUT`."""
        session = self.session
        token = uuid.uuid4().hex[:8]
        with self.bot.lock:
            session.waiting = token
        try:
            rows = [[(label, f"{action}:{session.id}:{token}")] for label, action in choices]
            self.bot.say(session.chat_id, text, [*rows, [("✖️ Отменить", f"cancel:{session.id}")]])
            self._check_cancelled(spec)  # a cancel that arrived just before `waiting` was set
            decision = session.decisions.get(timeout=self.bot.decision_timeout)
        except queue.Empty:
            raise RunCancelled(spec.id, "no answer from a person in time") from None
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
                 test_hosts: frozenset[str] = frozenset()) -> None:
        if not allowed_chats:
            raise ConfigError("TELEGRAM_ALLOWED_CHATS is empty: refusing to serve everyone with your model")
        self.api, self.provider, self.allowed, self.out_dir = api, provider, allowed_chats, Path(out_dir)
        self.sessions: dict[int, Session] = {}  # chat id -> its current document
        self.lock = threading.Lock()  # guards `sessions` and `Session.waiting`
        self.limit = RateLimit(per_minute)
        self.test_hosts = test_hosts
        self.publish = publish  # the owner allows the chats to create items in Jira and Qase
        self.decision_timeout: float = DECISION_TIMEOUT

    @classmethod
    def from_env(cls, provider: LLMProvider, transport: Transport = urllib_transport) -> "Bot":
        """Build a bot from TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_CHATS (comma-separated chat ids)."""
        allowed = {int(x) for x in env("TELEGRAM_ALLOWED_CHATS").replace(" ", "").split(",") if x}
        return cls(TelegramApi(env("TELEGRAM_BOT_TOKEN"), transport), provider, allowed, per_minute=_limit_from_env(),
                   publish=_publish_from_env(), test_hosts=_hosts_from_env())

    # --- messages to the chat ---

    def say(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None, quiet: bool = False) -> int | None:
        """Send a masked plain-text message with optional rows of (label, callback data) buttons; returns the message id."""
        params: dict = {"chat_id": chat_id, "text": mask_pii(text)[0][:4000], "link_preview_options": {"is_disabled": True}}
        if buttons:
            params["reply_markup"] = _keyboard(buttons)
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
        buttons = [[("✖️ Отменить", f"cancel:{session.id}")]]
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

    def send_step(self, session: Session, spec: AgentSpec, path: Path) -> None:
        """Send the result of one step with a caption that explains it. The autotests go as an archive.

        A failed upload is reported and the run goes on."""
        chat_id = session.chat_id
        try:
            caption = step_caption(spec, path.read_text(encoding="utf-8"))
            if spec.id != "autotests":
                self.send_masked(chat_id, spec.artifact, path.read_bytes(), caption)
                return
            self._bury(chat_id)
            when = f"Запущу их в конце на {session.test_url}" if session.test_url else "Не запускались: адреса из требований нет в списке разрешённых сайтов."
            self.api.send_document(
                chat_id, "autotests.zip", _zip_tests(path.parent / "autotests"),
                f"{caption}\n{when}",
            )
            gaps = path.parent / "autotests" / MISSING_FILE
            if dict(count_rows({spec.id: path.read_text(encoding="utf-8")}))["Missing inputs"] != "0" and gaps.is_file():
                self.send_masked(chat_id, MISSING_FILE, gaps.read_bytes(), "❓ Чего не хватает автотестам и какие кейсы от этого зависят.")
        except ApiError as exc:
            print(f"sending {spec.artifact} failed: {exc}", flush=True)
            self._say_quietly(chat_id, f"Не удалось отправить файл шага «{step_name(spec)}». Он сохранён в папке прогона.")

    def publish_step(self, session: Session, spec: AgentSpec, run_dir: Path) -> None:
        """Create the items of a finished step and send one picture of the list. A failure is reported and the run goes on."""
        target, name, _, caption = PUBLISH_STEPS[spec.id]
        session.marks[target] = "run"
        self.show_progress(session)
        try:
            keys = publish_run(run_dir, (target,), apply=True, running=True)[target]
        except (ApiError, ConfigError, ProviderError, OSError, ValueError) as exc:
            session.marks[target] = "failed"
            self.show_progress(session)
            self._say_quietly(session.chat_id, f"{name}: не получилось. {redact(str(exc))}\nПрогон продолжается.")
            return
        session.marks[target] = "done"
        text = f"📌 {caption} созданы: {len(keys)}" + (f", {keys[0]} … {keys[-1]}" if len(keys) > 1 else f", {keys[0]}" if keys else "")
        if not keys or not signed_in():
            self._say_quietly(session.chat_id, text + ("\nСнимка нет: владелец бота ещё не вошёл в браузере." if keys else ""))
            return
        try:
            self._bury(session.chat_id)
            self.api.send_photo(session.chat_id, f"{target}.png", capture_list(run_dir, target).read_bytes(), text)
        except (ApiError, ConfigError, OSError) as exc:
            print(f"picture of {target} failed: {redact(str(exc))}", flush=True)
            self._say_quietly(session.chat_id, text + "\nСнимок списка сделать не удалось.")

    def run_generated_tests(self, session: Session, run_dir: Path) -> None:
        """Execute the tests of a finished run on the allowed site and send the result with pictures. A failure is only reported."""
        chat_id = session.chat_id
        session.marks["tests"] = "run"
        self.show_progress(session)
        try:
            data = run_tests(run_dir, url=session.test_url, settings=settings_from_env(), timeout=TEST_TIMEOUT, build=True)
        except Exception as exc:  # the run itself is done; the chat must still get its closing message
            print(f"tests were not run: {type(exc).__name__}: {redact(str(exc))}", flush=True)
            session.marks["tests"] = "failed"
            self.show_progress(session)
            self._say_quietly(chat_id, f"Автотесты не запустились: {redact(str(exc))[:300]}")
            return
        session.marks["tests"] = "done"
        self.show_progress(session)
        self._say_quietly(chat_id, tests_summary(data))
        try:
            self.send_masked(chat_id, "test-run.md", (run_dir / "test-run.md").read_bytes(), "🧪 Результат каждого автотеста.")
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
        note = f"🗂 Подробные снимки карточек из Jira и Qase: {len(shots)}."
        if session.marks["details"] != "done":
            note += " Сняты не все, остальные можно доснять командой evidence."
        if not shots:
            self._say_quietly(session.chat_id, "Подробные снимки карточек сделать не удалось. Их можно снять командой evidence.")
            return
        data = _zip_files(shots, run_dir / FOLDER)
        if len(data) > MAX_ARCHIVE:
            self._say_quietly(session.chat_id, note + " Архив слишком большой для чата, снимки лежат в папке прогона.")
            return
        try:
            self._bury(session.chat_id)
            self.api.send_document(session.chat_id, "evidence.zip", data, note)
        except ApiError as exc:
            print(f"sending evidence.zip failed: {redact(str(exc))}", flush=True)
            self._say_quietly(session.chat_id, note + " Отправить архив не удалось, снимки лежат в папке прогона.")

    def _say_quietly(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None) -> None:
        """`say` for a background thread: a Telegram failure is logged instead of raised."""
        try:
            self.say(chat_id, text, buttons)
        except ApiError as exc:
            print(f"message failed: {exc}", flush=True)

    # --- incoming updates ---

    def requirements_from(self, message: dict, more: bool = False) -> tuple[str, str] | None:
        """(name for the chat, text) of a message: a small .md/.txt attachment with its caption, or plain text.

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
        return "ссылка" if not _URL.sub("", text).strip() else "сообщение", text

    def handle(self, update: dict) -> None:
        """Process one update. Everything from a chat outside the allow-list is ignored without an answer."""
        query = update.get("callback_query")
        message = (query or {}).get("message") or update.get("message") or {}
        chat_id = message.get("chat", {}).get("id")
        if chat_id is None or chat_id not in self.allowed:
            return
        serve, warn = self.limit.allow(chat_id)
        if not serve:
            if warn:
                self.say(chat_id, f"Слишком много сообщений: не больше {self.limit.per_minute} в минуту. Подождите немного.")
            return
        if query:
            self._on_button(chat_id, query, message)
            return
        self._bury(chat_id)
        text = message.get("text") or ""
        if text.startswith("/"):
            self._on_command(chat_id, text.split()[0].split("@")[0].lower())
        else:
            self._on_requirements(chat_id, message)

    def _on_command(self, chat_id: int, command: str) -> None:
        """Answer a command of the menu."""
        if command in ("/start", "/help"):
            text = WELCOME if command == "/start" else HELP
            self.say(chat_id, text.format(publish=PUBLISH_ON if self.publish else PUBLISH_OFF,
                                            tests=TESTS_ON + ", ".join(sorted(self.test_hosts)) + "." if self.test_hosts else TESTS_OFF), [[("📄 Показать пример", "example")]])
        elif command == "/example":
            self._offer_example(chat_id)
        elif command == "/status":
            session = self._running(chat_id)
            if not session:
                self.say(chat_id, "Сейчас ничего не запущено. " + SEND_GUIDE)
            else:
                self.say(chat_id, session.progress() + ("\n\nЖду вашего решения, кнопки выше." if session.waiting else ""))
        elif command == "/cancel":
            self._cancel(chat_id)
        else:
            self.say(chat_id, "Не знаю такой команды. " + SEND_GUIDE)

    def _on_requirements(self, chat_id: int, message: dict) -> None:
        """Add the message to the document that is being collected, or start a new one, and ask how to run it."""
        if self._running(chat_id):
            self.say(chat_id, "Прогон уже идёт. Дождитесь конца или отмените его: /cancel")
            return
        pending = self.sessions.get(chat_id)
        if pending and pending.is_example:
            pending = None
        part = self.requirements_from(message, more=pending is not None)
        if part is None:
            self.say(chat_id, SEND_GUIDE)
            return
        parts = [*(pending.parts if pending else []), part]
        if sum(len(text.encode()) for _, text in parts) > MAX_UPLOAD:
            self.say(chat_id, "Вместе получается больше 200 КБ, это сообщение не добавлено.")
            return
        self._offer(chat_id, parts)

    def _offer(self, chat_id: int, parts: list[tuple[str, str]], is_example: bool = False) -> None:
        """Remember a document that has not started yet and show its start buttons. The previous menu is removed.

        Telegram delivers a link, a file and a comment as separate messages, so all of them end up in one document."""
        old = self.sessions.get(chat_id)
        session = Session(chat_id, parts, is_example)
        with self.lock:
            self.sessions[chat_id] = session
        if old and old.menu_id is not None:
            try:
                self.api.call("deleteMessage", {"chat_id": chat_id, "message_id": old.menu_id})
            except ApiError:
                self._drop_buttons(chat_id, old.menu_id)  # too old to delete
        cancel = [("✖️ Отменить", f"cancel:{session.id}")]
        start = [[("▶️ Запустить всё", f"all:{session.id}")], [("👣 По шагам", f"steps:{session.id}")]]
        if self.publish:
            start.insert(1, [("📌 Запустить и завести в Jira и Qase", f"pub:{session.id}")])
        names = ", ".join(name for name, _ in parts)
        if is_example:
            session.menu_id = self.say(chat_id, "Можно запустить этот пример или прислать свои требования.", [*start, cancel])
        elif session.only_links():
            session.menu_id = self.say(chat_id, f"Получено: {names}. Теперь пришлите сами требования.", [cancel])
        else:
            session.menu_id = self.say(chat_id, f"Получено: {names}. Можно прислать ещё или запускать.", [*start, cancel])

    def _offer_example(self, chat_id: int) -> None:
        """Send the example document and offer to run it."""
        if self._running(chat_id):
            self.say(chat_id, "Прогон уже идёт. Дождитесь конца или отмените его: /cancel")
            return
        self.api.send_document(chat_id, "example.md", EXAMPLE.encode(), "Так могут выглядеть требования")
        self._offer(chat_id, [("example.md", EXAMPLE)], is_example=True)

    def _on_button(self, chat_id: int, query: dict, message: dict) -> None:
        """Act on a button. A button of a finished run or of an answered question only says that it is out of date."""
        action, _, rest = (query.get("data") or "").partition(":")
        session_id, _, token = rest.partition(":")
        note = ""
        if action == "example":
            self._offer_example(chat_id)
        elif action == "fix":
            self.say(chat_id, "Ответьте на вопросы в тексте требований и пришлите исправленный документ целиком: сообщением или файлом.")
            self._drop_buttons(chat_id, message.get("message_id"))
        elif action == "stop":  # the run has already ended at the blocker; this closes the question in the chat
            self.say(chat_id, "Прогон остановлен, дальше ничего не запускается. Новые требования можно прислать в любой момент.")
            self._drop_buttons(chat_id, message.get("message_id"))
        else:
            session = self.sessions.get(chat_id)
            if not session or session.id != session_id:
                note = "Эта кнопка уже не действует"
            elif action in ("all", "steps") or (action == "pub" and self.publish):
                if not self._start(session, by_step=action == "steps", publish=action == "pub"):
                    note = "Сейчас идёт другой прогон. Попробуйте, когда он закончится"
            elif action == "cancel":
                self._cancel(chat_id)
            elif not self._decide(session, token, action):
                note = "Эта кнопка уже не действует"
            if not note.startswith("Сейчас"):  # the start buttons stay usable while the bot is busy
                self._drop_buttons(chat_id, message.get("message_id"))
        try:
            self.api.call("answerCallbackQuery", {"callback_query_id": query.get("id"), "text": note})
        except ApiError:
            pass  # Telegram accepts the answer only for a short time; the action itself is done

    # --- the run ---

    def _running(self, chat_id: int) -> Session | None:
        """The session of the chat if its run has started and not finished."""
        session = self.sessions.get(chat_id)
        return session if session and session.thread else None

    def _decide(self, session: Session, token: str, action: str) -> bool:
        """Hand a decision to the waiting run. Returns False when the question is not open any more (a second press)."""
        with self.lock:
            if not token or session.waiting != token or action not in ("next", "rest", "retry", "publish"):
                return False
            session.waiting = ""
        session.decisions.put(action)
        return True

    def _cancel(self, chat_id: int) -> None:
        """Cancel the run of a chat or forget a document that has not started. A model call that is under way is not cut off."""
        with self.lock:
            session = self.sessions.get(chat_id)
            if session and not session.thread:
                del self.sessions[chat_id]
            waiting = bool(session and session.waiting)
            if session:
                session.cancelled.set()
        if not session:
            self.say(chat_id, "Отменять нечего: прогон не запущен.")
        elif not session.thread:
            self.say(chat_id, "Отменено. " + SEND_GUIDE)
        elif waiting:
            session.decisions.put("cancel")
        else:
            self.say(chat_id, "Останавливаю: текущий шаг закончится, следующий не начнётся.")

    def _start(self, session: Session, by_step: bool, publish: bool = False) -> bool:
        """Start the run in a background thread. Returns False while any run is active: the bot serves one at a time,
        because parallel runs would only slow each other down on a local model."""
        with self.lock:
            if any(s.thread for s in self.sessions.values()):
                return False
            session.by_step, session.publish = by_step, publish
            session.test_url = tested_site(session.requirements, self.test_hosts)
            session.thread = threading.Thread(target=self._work, args=(session,), daemon=True)
        session.thread.start()
        return True

    def _work(self, session: Session) -> None:
        """Body of the run's thread: run the pipeline and tell the chat how it ended. Never raises."""
        text, buttons = "", None
        self._say_quietly(session.chat_id, "Проверяю, что это требования к программе...")
        try:
            result = run_pipeline(
                session.requirements, self.provider, self.out_dir,
                on_injection=policy_from_env(BOT_DEFAULT_POLICY, "TELEGRAM_ON_INJECTION"), control=ChatControl(self, session),
                source="telegram", intake=True,
            )
            if session.test_url and not session.cancelled.is_set():
                self.run_generated_tests(session, result.run_dir)
            self.send_details(session, result.run_dir)
            text = _summary(result)
        except RunCancelled:
            text = "Прогон отменён. Готовые шаги сохранены."
        except (NotRequirements, InjectionStop):  # no details: they would only help to rephrase an attack
            text = REFUSAL
        except HumanEscalation as exc:
            text = self._explain_stop(session.chat_id, exc)
            buttons = [[("✏️ Прислать исправленные требования", "fix")], [("⏹ Остановить прогон", "stop")]]
        except (ProviderError, ApiError, OSError, ValueError) as exc:
            text = f"Прогон не удался: {redact(str(exc))}"
        except Exception as exc:  # the chat must learn that the run is over; the details stay on the owner's screen
            print(f"run failed: {type(exc).__name__}: {exc}", flush=True)
            text = "Прогон не удался из-за внутренней ошибки."
        finally:
            with self.lock:
                if self.sessions.get(session.chat_id) is session:
                    del self.sessions[session.chat_id]
        if session.progress_id is not None:  # the last message of the run says how it ended and shows all steps
            session.marks = {step: "failed" if mark == "run" else mark for step, mark in session.marks.items()}
            self._drop_progress(session)
            text = f"{text[:3400]}\n\n{session.progress()}"
        self._say_quietly(session.chat_id, text, buttons)

    def _explain_stop(self, chat_id: int, exc: HumanEscalation) -> str:
        """The message after a stop: the reason and the questions of the review, which is sent as a file too.

        The review is left out when the run never reached it or when it was withheld after a prompt leak."""
        text = f"Остановился, нужно решение человека: {exc}"
        run_dir = getattr(exc, "run_dir", None)
        review = run_dir / "review.md" if run_dir else None
        if exc.step != "review" or not review or not review.is_file():
            return text
        content = review.read_text(encoding="utf-8")
        if content.startswith(LEAK_MARK):
            return text
        try:
            self.send_masked(chat_id, "review.md", content.encode(), step_caption(AGENTS[0], content))
        except ApiError as error:
            print(f"sending review.md failed: {error}", flush=True)
        questions = questions_from(content)
        return f"{text}\n\n{questions}" if questions else text

    # --- polling ---

    def prepare(self) -> str:
        """Check the token, publish the command menu and the description of the bot; returns the bot's user name.

        Raises ConfigError when Telegram rejects the token. Any other failure is left to the polling loop, which retries."""
        name = ""
        try:
            name = self.api.call("getMe").get("username", "")
            self.api.call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS]})
            self.api.call("setMyDescription", {"description": ABOUT})
            self.api.call("setMyShortDescription", {"short_description": ABOUT_SHORT})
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


def _keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    """An inline keyboard from rows of (label, callback data)."""
    return {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row] for row in rows]}


def _summary(result: RunResult) -> str:
    """The closing message of a finished run."""
    text = "Готово, все шаги пройдены."
    if result.pii.total:
        text += f" До обращения к модели замаскировано персональных данных и секретов: {result.pii.total}."
    if result.missing_inputs:
        text += f" Автотестам не хватает данных: {result.missing_inputs}, список пришёл отдельным файлом после автотестов."
    return text


def _test_line(result: dict) -> str:
    """One test for the chat: the number of its case and what went wrong."""
    name = result["test"].rsplit("::", 1)[-1]
    number = re.match(r"test_tc_(\d+)_", name)
    return f"{'TC-' + number.group(1) if number else name}: {result['detail'].removeprefix('AssertionError: ')}"


def tests_summary(data: dict) -> str:
    """The result of the executed tests for the chat."""
    c = data["counts"]
    text = f"🧪 Автотесты на {data['url']}\n✅ прошли: {c['passed']}\n❌ упали: {c['failed']}"
    for state, label in (("blocked", "🚧 шаг не выполнился"), ("missing-input", "⏭ не хватает данных"), ("draft", "✏️ черновики"),
                         ("skipped", "⏭ пропущены"), ("error", "⚠️ ошибки в тестах")):
        if c[state]:
            text += f"\n{label}: {c[state]}"
    if data["timed_out"]:
        text += "\nВремя вышло, выполнены не все."
    bad = [_test_line(r)[:200] for r in data["results"] if r["state"] == "failed"]
    if bad:
        text += "\n\nУпали:\n" + "\n".join(bad[:15]) + "\n\nУпавший тест ещё не дефект: сначала проверьте тест и снимок."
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
