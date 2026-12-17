from __future__ import annotations


class ApiError(RuntimeError):
    """A remote API answered with an error or could not be reached."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ConfigError(RuntimeError):
    """A connector is missing a required setting (usually an environment variable)."""
