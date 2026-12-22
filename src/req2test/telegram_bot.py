"""Telegram front end: requirements arrive as a message or file, pipeline artifacts go back as documents.

It adds no analysis of its own; it calls `run_pipeline` and relays results. Only chats on the allow-list are served,
so a stranger cannot spend the owner's model quota, and masking happens inside the pipeline before any model call.
Started from the CLI; the HTTP transport is injectable for tests."""

from __future__ import annotations

import io
import json
import time
import urllib.parse
import uuid
import zipfile
from pathlib import Path

from .connectors.errors import ApiError, ConfigError, NetworkError
from .connectors.http import Transport, env, redact, urllib_transport
from .gates import HumanEscalation
from .injection import LEAK_MARK, policy_from_env
from .pii import mask_pii
from .pipeline import run_pipeline
from .providers import LLMProvider, ProviderError

# Base URL of the Telegram Bot API.
API = "https://api.telegram.org"
MAX_UPLOAD = 200_000  # bytes of requirements text we accept, checked on the reported size and on the downloaded bytes
# Injection policy of the bot when R2T_ON_INJECTION is unset: anyone in a chat can send a file, so high and critical
# findings stop the run. The command line keeps `flag` as its default.
BOT_DEFAULT_POLICY = "stop"
HELP = (
    "Send the requirements as a message or as a .md/.txt file. I will review them, plan tasks, design tests and "
    "autotests, and send the results back. Personal data and secrets are masked before the model sees the text."
)
# Artifacts sent back to the chat, in this order (those that exist).
RESULT_FILES = ("review.md", "tasks.md", "test-model.md", "autotests-review.md", "report.md")


class TelegramApi:
    """Minimal Telegram Bot API client: JSON calls, file download and multipart document upload."""

    def __init__(self, token: str, transport: Transport = urllib_transport) -> None:
        self.token, self.transport = token, transport

    def _send(self, *args) -> tuple:
        """Run the transport; a network failure becomes an ApiError with the bot token masked (it sits in the URL)."""
        try:
            return self.transport(*args)
        except NetworkError as exc:
            raise ApiError(f"Telegram request failed: {redact(str(exc), (self.token,))}") from None

    def call(self, method: str, params: dict | None = None) -> dict:
        """Call a Bot API method and return its `result`. Raises ApiError on an HTTP error or `ok: false`."""
        body = json.dumps(params or {}).encode()
        status, raw = self._send(
            "POST", f"{API}/bot{self.token}/{method}", {"Content-Type": "application/json"}, body
        )
        data = json.loads(raw or b"{}")
        if status >= 400 or not data.get("ok", False):
            raise ApiError(f"Telegram {method} failed: {data.get('description', status)}", status)
        return data["result"]

    def download(self, file_path: str) -> bytes:
        """Download a file by the path returned from `getFile`. Raises ApiError on an HTTP error."""
        status, raw = self._send("GET", f"{API}/file/bot{self.token}/{urllib.parse.quote(file_path)}", {}, None)
        if status >= 400:
            raise ApiError(f"Telegram file download failed: HTTP {status}", status)
        return raw

    def send_document(self, chat_id: int, name: str, data: bytes, caption: str = "") -> None:
        """Upload `data` as a document named `name` (multipart/form-data built by hand, no extra dependency)."""
        boundary = uuid.uuid4().hex
        parts = [("chat_id", str(chat_id)), ("caption", caption)]
        body = b""
        for key, value in parts:
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        status, raw = self._send(
            "POST", f"{API}/bot{self.token}/sendDocument",
            {"Content-Type": f"multipart/form-data; boundary={boundary}"}, body,
        )
        if status >= 400:
            raise ApiError(f"Telegram sendDocument failed: HTTP {status}: {raw[:200]!r}", status)


class Bot:
    """Long-polling bot: requirements in, pipeline artifacts out. Only chats on the allow-list are served."""

    def __init__(self, api: TelegramApi, provider: LLMProvider, allowed_chats: set[int], out_dir: str | Path = "runs") -> None:
        if not allowed_chats:
            raise ConfigError("TELEGRAM_ALLOWED_CHATS is empty: refusing to serve everyone with your model")
        self.api, self.provider, self.allowed, self.out_dir = api, provider, allowed_chats, Path(out_dir)

    @classmethod
    def from_env(cls, provider: LLMProvider, transport: Transport = urllib_transport) -> "Bot":
        """Build a bot from TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_CHATS (comma-separated chat ids)."""
        allowed = {int(x) for x in env("TELEGRAM_ALLOWED_CHATS").replace(" ", "").split(",") if x}
        return cls(TelegramApi(env("TELEGRAM_BOT_TOKEN"), transport), provider, allowed)

    def say(self, chat_id: int, text: str) -> None:
        """Send a text message, cut to fit Telegram's length limit."""
        self.api.call("sendMessage", {"chat_id": chat_id, "text": text[:4000]})

    def requirements_from(self, message: dict) -> str | None:
        """Requirements text from a message: a small .md/.txt attachment, or plain text of at least 20 characters.

        Returns None for anything else (commands, short text, other file types, oversized files)."""
        doc = message.get("document")
        if doc:
            name = doc.get("file_name", "").lower()
            if not name.endswith((".md", ".txt")) or doc.get("file_size", 0) > MAX_UPLOAD:
                return None
            path = self.api.call("getFile", {"file_id": doc["file_id"]})["file_path"]
            data = self.api.download(path)
            return data.decode("utf-8", "replace") if len(data) <= MAX_UPLOAD else None
        text = (message.get("text") or "").strip()
        return text if 20 <= len(text) <= MAX_UPLOAD and not text.startswith("/") else None

    def send_masked(self, chat_id: int, name: str, data: bytes, caption: str = "") -> None:
        """Send a text artifact after masking personal data and secrets again, so a model echo cannot leak them."""
        self.api.send_document(chat_id, name, mask_pii(data.decode("utf-8", "replace"))[0].encode(), caption)

    def handle(self, update: dict) -> None:
        """Process one update: ignore chats outside the allow-list, answer /help, otherwise run the pipeline and send the results.

        Pipeline failures are reported to the chat, not raised."""
        message = update.get("message") or {}
        chat_id = message.get("chat", {}).get("id")
        if chat_id is None or chat_id not in self.allowed:
            return  # silently ignore everyone else
        if (message.get("text") or "").split("@")[0] in ("/start", "/help"):
            self.say(chat_id, HELP)
            return
        requirements = self.requirements_from(message)
        if requirements is None:
            self.say(chat_id, "Send the requirements as text (at least 20 characters) or a .md/.txt file up to 200 KB.")
            return
        self.say(chat_id, "Got it, working on it. This can take a few minutes.")
        try:
            result = run_pipeline(requirements, self.provider, self.out_dir, on_injection=policy_from_env(BOT_DEFAULT_POLICY))
        except HumanEscalation as exc:
            self.say(chat_id, mask_pii(f"Stopped, a person has to decide: {exc}")[0])
            self._send_partial(chat_id, getattr(exc, "run_dir", None))
            return
        except (ProviderError, ApiError, OSError, ValueError) as exc:
            self.say(chat_id, f"Failed: {exc}")
            return
        masked = f" Masked {result.pii.total} personal-data/secret item(s) first." if result.pii.total else ""
        self.say(chat_id, f"Done.{masked}")
        for name in RESULT_FILES:
            file = result.run_dir / name
            if file.exists():
                self.send_masked(chat_id, name, file.read_bytes())
        tests = result.run_dir / "autotests"
        if tests.exists():
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in (*tests.rglob("*.py"), *tests.glob("MISSING.md")):
                    z.write(f, f.relative_to(tests))
            self.api.send_document(chat_id, "autotests.zip", buf.getvalue(), f"Generated pytest files (not executed); missing inputs: {result.missing_inputs}, see MISSING.md")

    def _send_partial(self, chat_id: int, run_dir: Path | None) -> None:
        """After a stop, send the review (what a person needs to decide) unless the run never reached it or it was withheld."""
        review = run_dir / "review.md" if run_dir else None
        if review and review.is_file() and not review.read_text(encoding="utf-8").startswith(LEAK_MARK):
            self.send_masked(chat_id, "review.md", review.read_bytes())

    def run_forever(self, poll_seconds: int = 30, sleep=time.sleep) -> None:
        """Long-poll for updates until the process is stopped; an API error pauses 5 seconds, a bad update is logged and skipped."""
        offset = None
        while True:
            try:
                updates = self.api.call("getUpdates", {"offset": offset, "timeout": poll_seconds})
            except ApiError:
                sleep(5)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    self.handle(update)
                except Exception as exc:  # one bad message must not stop the bot
                    print(f"error handling update {update.get('update_id')}: {exc}", flush=True)
