"""HTTP plumbing shared by the REST connectors (Jira, Qase, Confluence, Telegram).

Owns the JSON client, retries for reads, error mapping, URL checks and secret redaction. It must never follow a
redirect, send credentials over plain http to a remote host, retry a write, or put a token into an error message.
The transport is injectable, so tests run without a network."""

from __future__ import annotations

import base64
import http.client
import json
import os
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from .errors import (
    ApiError,
    AuthError,
    Conflict,
    ConfigError,
    NetworkError,
    NotFound,
    PermissionDenied,
    RateLimited,
    ValidationFailed,
)

# A transport performs one request; tests pass a fake with the same shape.
# (method, url, headers, body) -> (status, response body) or (status, response body, response headers)
Transport = Callable[[str, str, dict[str, str], bytes | None], tuple]

# Statuses worth repeating for a GET: rate limit and temporary gateway/server trouble.
RETRY_STATUSES = frozenset({429, 502, 503, 504})

# Short advice appended to the error message for common statuses.
_HINTS = {
    401: "Check the account email and the API token; the token may be expired or revoked",
    403: "The account has no permission for this action; check the project role and the token scopes",
    404: "Not found. Atlassian also answers 404 when the account has no access, so check the id, the URL and the permissions",
    409: "The resource changed or already exists; reload it and try again",
    422: "The service rejected the payload; see the field errors",
    429: "Rate limit reached; wait and run again",
}


def http_timeout() -> float:
    """Request timeout in seconds from R2T_HTTP_TIMEOUT; 30 when unset, invalid or not positive."""
    try:
        value = float(os.environ.get("R2T_HTTP_TIMEOUT", "").strip() or 30)
    except ValueError:
        return 30.0
    return value if value > 0 else 30.0


def http_retries() -> int:
    """How many times a GET is repeated after a retryable failure (R2T_HTTP_RETRIES); 3 when unset or invalid."""
    try:
        return max(0, int(os.environ.get("R2T_HTTP_RETRIES", "").strip() or 3))
    except ValueError:
        return 3


# The redaction patterns below match, in order: an Authorization header value, a `Basic`/`Bearer` credential,
# `token=`/`password:`-style pairs, a Telegram bot token inside a URL, and secret query parameters.
_AUTH_HEADER = re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)(?:(?:basic|bearer|token)\s+)?[A-Za-z0-9+/=._~-]{6,}")
_SCHEME = re.compile(r"(?i)\b(basic|bearer)\s+[A-Za-z0-9+/=._~-]{6,}")
_KEYED = re.compile(r"(?i)(['\"]?(?:token|api[_-]?key|password|secret)['\"]?\s*[:=]\s*['\"]?)[^\s'\",;&}]{4,}")
_BOT_URL = re.compile(r"(?i)(/(?:file/)?bot)\d{5,}:[A-Za-z0-9_-]{8,}")
_QUERY = re.compile(r"(?i)([?&](?:token|api[_-]?key|access_token)=)[^&\s]+")


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Mask tokens and Authorization values before text goes into an error message.

    `secrets` are known values (for example the client's own header values) replaced verbatim first; the patterns then
    catch the common shapes. It is a heuristic: a secret in an unusual shape would pass through."""
    # longest first: when one value is the beginning of another, the rest of the longer one must not stay
    for secret in sorted((s for s in secrets if s and len(s) >= 4), key=len, reverse=True):
        text = text.replace(secret, "***")
    text = _BOT_URL.sub(lambda m: m.group(1) + "***", text)
    text = _AUTH_HEADER.sub(lambda m: m.group(1) + "***", text)
    text = _SCHEME.sub(lambda m: m.group(1) + " ***", text)
    text = _KEYED.sub(lambda m: m.group(1) + "***", text)
    return _QUERY.sub(lambda m: m.group(1) + "***", text)


def _ssl_context() -> ssl.SSLContext:
    """A verifying TLS context, using the certifi CA bundle when it is installed."""
    try:  # python.org builds on macOS ship without CA certificates; certifi fixes that
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: urllib would resend the Authorization header to the new host and turn a POST into a GET.

    A redirect is reported as an `ApiError` so a wrong base URL is noticed instead of leaking credentials."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        """Refuse every redirect by raising ApiError that names the target host."""
        raise ApiError(
            f"the server redirected to {_host_of(newurl) or 'another address'} (HTTP {code}); redirects are not followed",
            code,
            "Check the base URL: use the exact address of the service",
        )


def _host_of(url: str) -> str:
    """Lower-cased host name of `url`, or an empty string."""
    return (urllib.parse.urlsplit(url).hostname or "").lower()


# Hosts where plain http is acceptable (local mocks and servers).
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


def require_https(url: str, what: str) -> str:
    """The URL without a trailing slash; it must be https (plain http only for a loopback host) and have a host.

    `what` names the setting in the error. Raises ConfigError otherwise."""
    url = url.strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if not host or not (parts.scheme == "https" or (parts.scheme == "http" and host in _LOOPBACK)):
        raise ConfigError(f"{what} must start with https:// (http:// is allowed only for localhost)")
    return url


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple:
    """The real transport. Returns (status, body, headers) for any HTTP status, including 4xx and 5xx.

    Redirects are refused. Connection failures and timeouts raise NetworkError with the URL redacted."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_RefuseRedirects, urllib.request.HTTPSHandler(context=_ssl_context()))
    try:
        with opener.open(req, timeout=http_timeout()) as resp:
            return resp.status, resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        except (OSError, http.client.HTTPException):  # the status is known, only the explanation is lost
            body = b""
        return exc.code, body, dict(exc.headers.items()) if exc.headers else {}
    except urllib.error.URLError as exc:
        raise NetworkError(f"cannot reach {redact(url)}: {redact(str(exc.reason))}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise NetworkError(f"timeout while calling {redact(url)}") from exc
    except (OSError, http.client.HTTPException) as exc:  # reset, closed without an answer, cut off in the middle
        raise NetworkError(f"connection to {redact(url)} was lost: {type(exc).__name__}") from exc


def require_project(client: "JsonClient", path: str, what: str) -> None:
    """Refuse to go on when the project itself cannot be read: then a 404 for an item means "no access", not "deleted"."""
    try:
        client.request("GET", path)
    except NotFound:
        raise ConfigError(f"{what} is not visible with these settings, nothing was deleted") from None


def basic_auth(user: str, token: str) -> str:
    """The value of an HTTP Basic `Authorization` header for `user` and `token`."""
    return "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()


def env(*names: str) -> str:
    """First non-empty environment variable among `names` (later names are fallbacks). Raises ConfigError if none is set."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise ConfigError(f"set {' or '.join(names)} (see .env.example)")


def _retry_after(headers: dict) -> float | None:
    """Seconds from a `Retry-After` header (case-insensitive), or None when absent or not a number."""
    for key, value in headers.items():
        if str(key).lower() == "retry-after":
            try:
                return max(0.0, float(str(value).strip()))
            except ValueError:
                return None
    return None


def _error_fields(body: object) -> dict:
    """Field-level problems from Qase (`errorFields`) and Jira (`errors`) error bodies."""
    if not isinstance(body, dict):
        return {}
    out: dict = {}
    for item in body.get("errorFields") or []:
        if isinstance(item, dict):
            out[str(item.get("field", "?"))] = str(item.get("error", item.get("message", "")))
    errors = body.get("errors")
    if isinstance(errors, dict):
        out.update({str(k): str(v) for k, v in errors.items()})
    return out


def _error_summary(body: object, raw: bytes) -> str:
    """A short human text for an error answer: its message fields, else the first 300 characters of the raw body."""
    if isinstance(body, dict):
        parts = [str(body[k]) for k in ("message", "error") if body.get(k)]
        msgs = body.get("errorMessages")
        if isinstance(msgs, list):
            parts += [str(m) for m in msgs]
        if parts:
            return "; ".join(parts)
    return raw.decode("utf-8", "replace").strip()[:300]


class JsonClient:
    """Tiny JSON-over-HTTP client. The transport is injectable so tests never touch the network.

    GET requests are retried on 429/502/503/504 and on network failures with exponential backoff and
    jitter (Retry-After wins when present). Writes are never retried: a repeated POST could create a duplicate.
    """

    def __init__(
        self,
        base_url: str,
        headers: dict[str, str],
        transport: Transport = urllib_transport,
        *,
        retries: int | None = None,
        backoff: float = 0.5,
        max_delay: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"Accept": "application/json", "Content-Type": "application/json", **headers}
        self.transport = transport
        self.retries = http_retries() if retries is None else max(0, retries)
        self.backoff, self.max_delay, self.sleep, self.jitter = backoff, max_delay, sleep, jitter

    def _secrets(self) -> tuple[str, ...]:
        """Header values (and the part after the scheme word) that must be masked in this client's errors."""
        found: list[str] = []
        for value in self.headers.values():
            found.append(value)
            if " " in value:
                found.append(value.split(" ", 1)[1])
        return tuple(found)

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        """Seconds to wait before retry number `attempt`: the server's Retry-After, else exponential backoff with jitter; capped."""
        if retry_after is not None:
            return min(retry_after, self.max_delay)
        return min(self.backoff * (2**attempt) * (1 + self.jitter()), self.max_delay)

    def _fail(self, method: str, path: str, status: int, raw: bytes, retry_after: float | None) -> None:
        """Always raises: map an HTTP error status to the matching `ApiError` subclass, with redacted text and a hint."""
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = None
        secrets = self._secrets()
        message = f"{method} {path} -> HTTP {status}: {redact(_error_summary(body, raw), secrets)}"
        hint = _HINTS.get(status, "")
        if status == 401:
            raise AuthError(message, status, hint)
        if status == 403:
            raise PermissionDenied(message, status, hint)
        if status == 404:
            raise NotFound(message, status, hint)
        if status == 409:
            raise Conflict(message, status, hint)
        if status in (400, 422):
            fields = {k: redact(v, secrets) for k, v in _error_fields(body).items()}
            detail = "; ".join(f"{k}: {v}" for k, v in fields.items())
            raise ValidationFailed(message + (f" ({detail})" if detail else ""), status, hint if status == 422 else "", fields)
        if status == 429:
            raise RateLimited(message, status, hint, retry_after)
        raise ApiError(message, status, "The service had a problem; try again later" if status >= 500 else "")

    def request(self, method: str, path: str, *, body: dict | None = None, params: dict | None = None) -> dict:
        """Send one JSON request and return the decoded JSON object ({} for an empty answer).

        Raises an `ApiError` subclass for HTTP errors and `NetworkError` for connection problems or an answer that
        is not JSON (usually a login or proxy page). Only GET is retried."""
        url = f"{self.base_url}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        attempts = 1 + (self.retries if method.upper() == "GET" else 0)
        status, raw = 0, b""
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                result = self.transport(method, url, self.headers, data)
            except NetworkError:
                if last:
                    raise
                self.sleep(self._delay(attempt, None))
                continue
            except ApiError:
                raise
            except OSError as exc:  # includes TimeoutError and socket.timeout
                if last:
                    text = redact(str(exc) or type(exc).__name__, self._secrets())
                    raise NetworkError(f"{method} {path} failed: {text}") from exc
                self.sleep(self._delay(attempt, None))
                continue
            status, raw = result[0], result[1]
            headers = result[2] if len(result) > 2 else {}
            if status < 400:
                break
            retry_after = _retry_after(headers)
            if status in RETRY_STATUSES and not last:
                self.sleep(self._delay(attempt, retry_after))
                continue
            self._fail(method, path, status, raw, retry_after)
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except ValueError as exc:
            snippet = redact(raw.decode("utf-8", "replace").strip()[:80].replace("\n", " "), self._secrets())
            raise NetworkError(
                f"{method} {path} -> HTTP {status}: the answer is not JSON ({snippet!r})",
                status,
                "A login or proxy page instead of the API usually means a wrong URL or an expired session",
            ) from exc
