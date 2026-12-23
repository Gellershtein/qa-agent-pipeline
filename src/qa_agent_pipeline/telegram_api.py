"""Minimal Telegram Bot API client: JSON calls, file download and document upload, on the standard library.

Role: the only place that talks to Telegram. It knows nothing about requirements or runs. The bot token is a part of
every URL, so each network error is re-raised with the token masked. Called by `telegram_bot`."""

from __future__ import annotations

import json
import time
import urllib.parse
import uuid

from .connectors.errors import ApiError, NetworkError
from .connectors.http import Transport, redact, urllib_transport

# Base URL of the Telegram Bot API.
API = "https://api.telegram.org"
# Seconds before a request that lost its connection is sent again. A message may arrive twice, which is better than not at all.
RETRY_PAUSES = (1.0, 3.0)


class TelegramApi:
    """Calls the Bot API with one bot token. Every failure is an `ApiError` whose text never holds the token."""

    def __init__(self, token: str, transport: Transport = urllib_transport) -> None:
        self.token, self.transport = token, transport
        self.pauses = RETRY_PAUSES

    def _send(self, *args, retry: bool = True) -> tuple[int, bytes]:
        """Run the transport and return (status, body); the response headers are not needed here.

        A lost connection is tried again after each of `pauses`, unless `retry` is off."""
        pauses = list(self.pauses) if retry else []
        while True:
            try:
                status, raw, *_headers = self.transport(*args)
                return status, raw
            except NetworkError as exc:
                if not pauses:
                    raise ApiError(f"Telegram request failed: {redact(str(exc), (self.token,))}") from None
                time.sleep(pauses.pop(0))

    def call(self, method: str, params: dict | None = None):
        """Call a Bot API method and return its `result`. Raises ApiError on an HTTP error, `ok: false` or an answer that is not JSON."""
        body = json.dumps(params or {}).encode()
        status, raw = self._send("POST", f"{API}/bot{self.token}/{method}", {"Content-Type": "application/json"}, body,
                                 retry=method != "getUpdates")  # the polling loop repeats that one itself
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            raise ApiError(f"Telegram {method} failed: HTTP {status}, the answer is not JSON", status) from None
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
        """Upload `data` as a document named `name`."""
        self._upload("sendDocument", "document", chat_id, name, data, caption)

    def send_photo(self, chat_id: int, name: str, data: bytes, caption: str = "") -> None:
        """Upload a picture that the chat shows at once; Telegram scales it down."""
        self._upload("sendPhoto", "photo", chat_id, name, data, caption)

    def _upload(self, method: str, kind: str, chat_id: int, name: str, data: bytes, caption: str) -> None:
        """Send one file (multipart/form-data built by hand, no extra dependency)."""
        boundary = uuid.uuid4().hex
        body = b""
        for key, value in (("chat_id", str(chat_id)), ("caption", caption)):
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{kind}"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        status, raw = self._send(
            "POST", f"{API}/bot{self.token}/{method}",
            {"Content-Type": f"multipart/form-data; boundary={boundary}"}, body,
        )
        if status >= 400:
            raise ApiError(f"Telegram {method} failed: HTTP {status}: {raw[:200]!r}", status)
