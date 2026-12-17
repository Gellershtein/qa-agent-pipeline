from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class RequirementsSource(ABC):
    """Where requirements come from (file, Confluence page, ...)."""

    @abstractmethod
    def load(self) -> str: ...


class TaskTracker(ABC):
    """Where the planner's tasks can be published (Jira, ...)."""

    @abstractmethod
    def create_tasks(self, tasks_markdown: str) -> list[str]:
        """Create issues and return their keys."""


class TestManagement(ABC):
    """Where the test model can be published (Qase, ...)."""

    __test__ = False  # not a pytest class

    @abstractmethod
    def publish(self, test_model_markdown: str) -> list[str]:
        """Create test cases and return their ids."""


class FileSource(RequirementsSource):
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> str:
        text = self.path.read_text(encoding="utf-8").strip()
        if not text:
            raise ValueError(f"requirements file is empty: {self.path}")
        return text
