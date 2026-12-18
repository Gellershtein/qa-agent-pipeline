from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath

# The agent answers with `### tests/test_x.py` headings, each followed by a ```python fenced block.
_FILE = re.compile(r"^###\s+(\S+\.py)\s*\n+```(?:python|py)?\n(.*?)\n```", re.MULTILINE | re.DOTALL)
_SAFE_NAME = re.compile(r"^(?:tests/)?test_[a-z0-9_]+\.py$")


def extract_files(output: str) -> dict[str, str]:
    """Pull `{path: source}` out of the autotests answer."""
    return {m.group(1): m.group(2) for m in _FILE.finditer(output)}


def validate(output: str) -> list[str]:
    """Static checks only: the generated code is never executed here."""
    files = extract_files(output)
    if not files:
        return ["no test files found: use `### tests/test_<name>.py` followed by a ```python block"]
    issues = []
    for path, source in files.items():
        if not _SAFE_NAME.match(path) or ".." in PurePosixPath(path).parts:
            issues.append(f"unsafe or badly named file '{path}' (use tests/test_<name>.py)")
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            issues.append(f"{path}: syntax error at line {exc.lineno}: {exc.msg}")
            continue
        if not any(isinstance(n, ast.FunctionDef) and n.name.startswith("test_") for n in ast.walk(tree)):
            issues.append(f"{path}: no test_* function")
    return issues


def write_files(output: str, run_dir: Path) -> list[Path]:
    """Write validated test files under `<run_dir>/autotests/`. Call only after `validate` returned no issues."""
    base = run_dir / "autotests"
    written = []
    for rel, source in extract_files(output).items():
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.rstrip() + "\n", encoding="utf-8")
        written.append(target)
    return written
