"""What the bot sends to a chat: messages, buttons, the keyboard, files and the progress message.

Role: the base class of the bot. Everything that carries text of a person or a model is masked here before it leaves."""

from __future__ import annotations

from .bot_session import Session
from .bot_texts import DEFAULT, localized, tr
from .connectors.errors import ApiError
from .pii import mask_pii
from .telegram_api import TelegramApi

# The keyboard under the input field, by rows.
KEYBOARD = (("example", "status"), ("about", "language"), ("cancel", "help"))


class Chat:
    """Sends to the chats. `Bot` provides the API client, the languages and the sessions."""

    api: TelegramApi
    languages: dict[int, str]  # chat id -> language
    sessions: dict[int, Session]  # chat id -> its current document

    def tr(self, chat_id: int, key: str, **values: object) -> str:
        """A text in the language of this chat."""
        return tr(self.languages.get(chat_id, DEFAULT), key, **values)

    def say(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None, quiet: bool = False,
            keys: bool = False) -> int | None:
        """Send a masked plain-text message with optional rows of (label, callback data) buttons, or with the keyboard under the input
        field (`keys`): Telegram accepts one of the two in a message. Returns the message id."""
        params: dict = {"chat_id": chat_id, "text": mask_pii(text)[0][:4000], "link_preview_options": {"is_disabled": True}}
        if buttons:
            params["reply_markup"] = inline_keyboard(buttons)
        elif keys:
            params["reply_markup"] = reply_keyboard(self.languages.get(chat_id, DEFAULT), KEYBOARD, "key.hint")
        if quiet:
            params["disable_notification"] = True
        self._bury(chat_id)
        sent = self.api.call("sendMessage", params)
        return sent.get("message_id") if isinstance(sent, dict) else None

    def _say_quietly(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]] | None = None) -> None:
        """`say` for a background thread: a Telegram failure is logged instead of raised."""
        try:
            self.say(chat_id, text, buttons)
        except ApiError as exc:
            print(f"message failed: {exc}", flush=True)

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
                    "reply_markup": inline_keyboard(buttons),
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

    def _show(self, chat_id: int, text: str, buttons: list[list[tuple[str, str]]], message_id: int | None) -> None:
        """Put a text of the program, never of a person or a model, in place of a message, or send it when that is not possible."""
        params = {"chat_id": chat_id, "text": text, "reply_markup": inline_keyboard(buttons)}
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


def reply_keyboard(language: str, rows: tuple[tuple[str, ...], ...], hint: str) -> dict:
    """The keyboard under the input field; the person can fold it with the icon next to the field."""
    return {
        "keyboard": [[{"text": tr(language, f"key.{key}")} for key in row] for row in rows],
        "resize_keyboard": True, "input_field_placeholder": tr(language, hint),
    }


def inline_keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    """An inline keyboard from rows of (label, callback data); an https address instead of the data makes a link."""
    return {"inline_keyboard": [
        [{"text": label, "url" if data.startswith("https://") else "callback_data": data} for label, data in row] for row in rows
    ]}
