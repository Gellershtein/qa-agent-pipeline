"""Interfaces of the outside systems the flow talks to, and the local file source.

`RequirementsSource` feeds the start of the flow; `TaskTracker` and `TestManagement` receive its results at the end.
Implementations (Jira, Qase, Confluence, MCP variants) live in sibling modules; the pipeline sees only these types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path


class RequirementsSource(ABC):
    """Where requirements come from (file, Confluence page, ...)."""

    @abstractmethod
    def load(self) -> str:
        """Return the requirements as plain text."""


class TaskTracker(ABC):
    """Where the planner's tasks can be published (Jira, ...)."""

    on_created: Callable[[str], None] | None = None  # told each new key at once by the direct (REST) writers

    @abstractmethod
    def create_tasks(self, tasks_markdown: str) -> list[str]:
        """Create issues and return their keys."""


class TestManagement(ABC):
    """Where the test model can be published (Qase, ...)."""

    __test__ = False  # not a pytest class
    on_created: Callable[[str], None] | None = None  # told each new key at once by the direct (REST) writers

    @abstractmethod
    def publish(self, test_model_markdown: str) -> list[str]:
        """Create test cases and return their ids."""


class FileSource(RequirementsSource):
    """Requirements read from a local UTF-8 text or markdown file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> str:
        """Return the stripped file text. Raises ValueError if the file is empty."""
        text = self.path.read_text(encoding="utf-8").strip()
        if not text:
            raise ValueError(f"requirements file is empty: {self.path}")
        return text
