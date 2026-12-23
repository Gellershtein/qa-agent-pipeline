"""Every module, class and public function of the package carries a docstring, so the code explains who does what."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "qa_agent_pipeline"
FILES = sorted(p for p in SRC.rglob("*.py"))


def _definitions(tree):
    """Module-level functions and classes and the methods of those classes; helpers nested in functions are skipped."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node
            if isinstance(node, ast.ClassDef):
                yield from (n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(SRC)))
def test_module_and_public_definitions_are_documented(path):
    tree = ast.parse(path.read_text("utf-8"))
    problems = []
    if ast.get_docstring(tree) is None:
        problems.append("module docstring")
    for node in _definitions(tree):
        if not node.name.startswith("_") and ast.get_docstring(node) is None:
            problems.append(f"{node.name} (line {node.lineno})")
    assert not problems, f"{path.relative_to(SRC)} lacks: {', '.join(problems)}"
