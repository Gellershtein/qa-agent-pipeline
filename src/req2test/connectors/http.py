from __future__ import annotations

import base64
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from .errors import ApiError, ConfigError

# (method, url, headers, body) -> (status, response body)
Transport = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


def _ssl_context() -> ssl.SSLContext:
    try:  # python.org builds on macOS ship without CA certificates; certifi fixes that
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except urllib.error.URLError as exc:
        raise ApiError(f"cannot reach {url}: {exc.reason}") from exc


def basic_auth(user: str, token: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()


def env(*names: str) -> str:
    """First non-empty environment variable among `names` (later names are fallbacks)."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise ConfigError(f"set {' or '.join(names)} (see .env.example)")


class JsonClient:
    """Tiny JSON-over-HTTP client. The transport is injectable so tests never touch the network."""

    def __init__(self, base_url: str, headers: dict[str, str], transport: Transport = urllib_transport) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"Accept": "application/json", "Content-Type": "application/json", **headers}
        self.transport = transport

    def request(self, method: str, path: str, *, body: dict | None = None, params: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        status, raw = self.transport(method, url, self.headers, data)
        if status >= 400:
            raise ApiError(f"{method} {path} -> HTTP {status}: {raw.decode('utf-8', 'replace')[:300]}", status)
        return json.loads(raw) if raw else {}
