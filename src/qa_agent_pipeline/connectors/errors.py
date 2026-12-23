"""Error types shared by all connectors.

Every remote failure maps to one `ApiError` subclass (by HTTP status or failure kind) so callers can react to the kind
of problem without parsing messages. `ConfigError` is separate: it means a local setting is missing, not a remote fault."""

from __future__ import annotations


class ApiError(RuntimeError):
    """A remote API answered with an error or could not be reached."""

    def __init__(self, message: str, status: int | None = None, hint: str = "") -> None:
        super().__init__(f"{message}. {hint}" if hint else message)
        self.status = status
        self.hint = hint


class NetworkError(ApiError):
    """The server could not be reached, timed out or answered with something that is not JSON."""


class AuthError(ApiError):
    """HTTP 401."""


class PermissionDenied(ApiError):
    """HTTP 403."""


class NotFound(ApiError):
    """HTTP 404."""


class Conflict(ApiError):
    """HTTP 409."""


class ValidationFailed(ApiError):
    """HTTP 400/422: the payload was rejected; `fields` maps field names to messages."""

    def __init__(self, message: str, status: int | None = None, hint: str = "", fields: dict | None = None) -> None:
        super().__init__(message, status, hint)
        self.fields = fields or {}


class RateLimited(ApiError):
    """HTTP 429; `retry_after` is the number of seconds the server asked to wait, if it said."""

    def __init__(self, message: str, status: int | None = None, hint: str = "", retry_after: float | None = None) -> None:
        super().__init__(message, status, hint)
        self.retry_after = retry_after


class PartialFailure(ApiError):
    """A write stopped half-way: `created` lists what already exists remotely, `failed_at` the item that failed."""

    def __init__(
        self, message: str, created: list[str], failed_at: str = "", cause: ApiError | None = None,
        existing: list[str] | None = None,
    ) -> None:
        super().__init__(message, cause.status if cause else None)
        self.created = list(created)
        self.existing = list(existing or [])
        self.failed_at = failed_at
        self.cause = cause


class NothingCreated(ApiError):
    """A write failed before it began: it is certain that nothing exists remotely, so it can simply be repeated."""


class ConfigError(RuntimeError):
    """A connector is missing a required setting (usually an environment variable)."""
