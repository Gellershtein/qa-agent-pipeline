from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath

# The agent answers with `### tests/test_x.py` headings, each followed by a ```python fenced block.
_FILE = re.compile(r"^###\s+(\S+\.py)[ \t]*\n+```[^\n]*\n(.*?)\n```", re.MULTILINE | re.DOTALL)
_SAFE_NAME = re.compile(r"^(?:tests/)?test_[a-z0-9_]+\.py$")
_FILE_NUMBER = re.compile(r"test_tc_(\d+)_")
# Generated tests may import only these; subprocess, socket, os, urllib and the like are refused.
ALLOWED_IMPORTS = frozenset(
    {"pytest", "re", "json", "math", "decimal", "datetime", "typing", "collections", "itertools", "string", "uuid"}
)
_DENIED_CALLS = frozenset({"open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "getattr"})


def extract_files(output: str) -> dict[str, str]:
    """Pull `{path: source}` out of the autotests answer."""
    return {m.group(1): m.group(2) for m in _FILE.finditer(output.replace("\r\n", "\n").replace("\r", "\n"))}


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
        tests = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
        if not tests:
            issues.append(f"{path}: no test_* function")
            continue
        issues.extend(_check_source(path, tree, tests))
    return issues


def _check_source(path: str, tree: ast.AST, tests: list[ast.FunctionDef]) -> list[str]:
    """What the prompt promises, enforced: allowed imports only, no file or code-execution calls, real assertions."""
    issues = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            roots = [(node.module or "").split(".")[0]] if node.level == 0 else ["<relative>"]
        else:
            roots = []
        for root in roots:
            if root not in ALLOWED_IMPORTS:
                issues.append(f"{path}: import of '{root}' is not allowed (allowed: {', '.join(sorted(ALLOWED_IMPORTS))})")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _DENIED_CALLS:
            issues.append(f"{path}: call to '{node.func.id}' is not allowed in a generated test")
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Constant) and node.test.value:
            issues.append(f"{path}: line {node.lineno}: `assert <constant>` always passes; check the expected result")
    number = _FILE_NUMBER.search(path.rsplit("/", 1)[-1])
    for fn in tests:
        if not re.match(r"test_tc_\d+_", fn.name):
            issues.append(f"{path}: test function '{fn.name}' must be named test_tc_<n>_<slug>")
        elif number and not fn.name.startswith(f"test_tc_{number.group(1)}_"):
            issues.append(f"{path}: function '{fn.name}' does not match the test case number in the file name")
        if not re.search(r"Covers:\s*R-\d+", ast.get_docstring(fn) or ""):
            issues.append(f"{path}: '{fn.name}' needs a docstring with `Covers: R-n`")
        checks = any(isinstance(n, ast.Assert) for n in ast.walk(fn)) or any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("skip", "fail", "raises")
            for n in ast.walk(fn)
        )
        if not checks:
            issues.append(f"{path}: '{fn.name}' has no assert (or pytest.skip / pytest.raises)")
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
