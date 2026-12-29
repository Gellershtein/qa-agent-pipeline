"""One requirements document in one chat: its state, the names and captions of its steps, and the answers to its review.

Role: data and texts without any request to Telegram; used by `bot_control`, `bot_results` and `telegram_bot`."""

from __future__ import annotations

import queue
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .agents import AGENTS, AgentSpec
from .bot_settings import LINK
from .bot_texts import DEFAULT, numbers, tr
from .counts import count_rows
from .md import sections
from .pipeline import RunCancelled

MIN_TEXT = 20  # a shorter message is not a requirements document
# Step after which something can be published, and where to.
PUBLISH_STEPS = {"tasks": "jira", "test-model": "qase"}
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
    blocked: bool = False  # the review ended this run at a blocker, so it never goes on without the answers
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
        return len(LINK.sub("", self.requirements).strip()) < MIN_TEXT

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
