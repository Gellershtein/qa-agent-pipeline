"""How a person in a chat steers a run: the questions between the steps, the answers to the review, a repeat or a cancel.

Role: the `RunControl` that `telegram_bot` hands to the pipeline. It runs in the thread of the run and never skips a gate or a blocker."""

from __future__ import annotations

import queue
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from .agents import AgentSpec
from .bot_session import PUBLISH_STEPS, Answered, Session, step_name
from .bot_texts import tr
from .connectors.errors import ApiError
from .connectors.http import redact
from .counts import count_rows
from .md import sections
from .pipeline import RunCancelled, RunControl
from .supervisor import RETURN, Decision

if TYPE_CHECKING:
    from .telegram_bot import Bot

# A question with buttons is sent again after a failure: without it the run could only end.
ASK_ATTEMPTS = 5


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
