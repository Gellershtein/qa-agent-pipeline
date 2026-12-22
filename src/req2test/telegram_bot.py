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
from .pipeline import run_pipeline
from .providers import LLMProvider, ProviderError

API = "https://api.telegram.org"
MAX_UPLOAD = 200_000  # bytes of requirements text we accept
HELP = (
    "Send the requirements as a message or as a .md/.txt file. I will review them, plan tasks, design tests and "
    "autotests, and send the results back. Personal data and secrets are masked before the model sees the text."
)
RESULT_FILES = ("review.md", "tasks.md", "test-model.md", "autotests-review.md", "report.md")


class TelegramApi:
    def __init__(self, token: str, transport: Transport = urllib_transport) -> None:
        self.token, self.transport = token, transport

    def _send(self, *args) -> tuple:
        try:
            return self.transport(*args)
        except NetworkError as exc:
            raise ApiError(f"Telegram request failed: {redact(str(exc), (self.token,))}") from None

    def call(self, method: str, params: dict | None = None) -> dict:
        body = json.dumps(params or {}).encode()
        status, raw = self._send(
            "POST", f"{API}/bot{self.token}/{method}", {"Content-Type": "application/json"}, body
        )
        data = json.loads(raw or b"{}")
        if status >= 400 or not data.get("ok", False):
            raise ApiError(f"Telegram {method} failed: {data.get('description', status)}", status)
        return data["result"]

    def download(self, file_path: str) -> bytes:
        status, raw = self._send("GET", f"{API}/file/bot{self.token}/{urllib.parse.quote(file_path)}", {}, None)
        if status >= 400:
            raise ApiError(f"Telegram file download failed: HTTP {status}", status)
        return raw

    def send_document(self, chat_id: int, name: str, data: bytes, caption: str = "") -> None:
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
        allowed = {int(x) for x in env("TELEGRAM_ALLOWED_CHATS").replace(" ", "").split(",") if x}
        return cls(TelegramApi(env("TELEGRAM_BOT_TOKEN"), transport), provider, allowed)

    def say(self, chat_id: int, text: str) -> None:
        self.api.call("sendMessage", {"chat_id": chat_id, "text": text[:4000]})

    def requirements_from(self, message: dict) -> str | None:
        doc = message.get("document")
        if doc:
            name = doc.get("file_name", "").lower()
            if not name.endswith((".md", ".txt")) or doc.get("file_size", 0) > MAX_UPLOAD:
                return None
            path = self.api.call("getFile", {"file_id": doc["file_id"]})["file_path"]
            return self.api.download(path).decode("utf-8", "replace")
        text = (message.get("text") or "").strip()
        return text if len(text) >= 20 and not text.startswith("/") else None

    def handle(self, update: dict) -> None:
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
            result = run_pipeline(requirements, self.provider, self.out_dir)
        except HumanEscalation as exc:
            self.say(chat_id, f"Stopped, a person has to decide: {exc}")
            return
        except (ProviderError, ApiError, OSError, ValueError) as exc:
            self.say(chat_id, f"Failed: {exc}")
            return
        masked = f" Masked {result.pii.total} personal-data/secret item(s) first." if result.pii.total else ""
        self.say(chat_id, f"Done.{masked}")
        for name in RESULT_FILES:
            file = result.run_dir / name
            if file.exists():
                self.api.send_document(chat_id, name, file.read_bytes())
        tests = result.run_dir / "autotests"
        if tests.exists():
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in tests.rglob("*.py"):
                    z.write(f, f.relative_to(tests))
            self.api.send_document(chat_id, "autotests.zip", buf.getvalue(), "Generated pytest files (not executed)")

    def run_forever(self, poll_seconds: int = 30, sleep=time.sleep) -> None:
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
