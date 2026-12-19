"""Connectors to outside systems: where requirements come from and where tasks and test cases go.

Sources and sinks are optional and sit at the edges of the flow (requirements in, tasks and test model out).
This package re-exports the interfaces, the concrete connectors and the error types for the CLI and the bot."""

from .base import FileSource, RequirementsSource, TaskTracker, TestManagement
from .confluence import ConfluenceSource
from .errors import (
    ApiError,
    AuthError,
    Conflict,
    ConfigError,
    NetworkError,
    NotFound,
    PartialFailure,
    PermissionDenied,
    RateLimited,
    ValidationFailed,
)
from .jira import JiraTracker
from .jira_mcp import JiraMcpTracker
from .qase import QaseManagement
from .qase_mcp import QaseMcpManagement

__all__ = [
    "ApiError",
    "AuthError",
    "Conflict",
    "ConfigError",
    "NetworkError",
    "NotFound",
    "PartialFailure",
    "PermissionDenied",
    "RateLimited",
    "ValidationFailed",
    "ConfluenceSource",
    "FileSource",
    "JiraMcpTracker",
    "JiraTracker",
    "QaseManagement",
    "QaseMcpManagement",
    "RequirementsSource",
    "TaskTracker",
    "TestManagement",
]
