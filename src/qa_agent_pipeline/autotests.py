"""Static validation and extraction of the test files the autotests agent writes.

Role in the flow: step "autotests". Parses the answer, checks it with `ast` and writes the files under the run
folder. It must never import, execute or run the generated code: the checks are a heuristic filter, not a sandbox.
Called by `agents` (as the gate validator) and `pipeline` (to write the files).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath

from .browser import ACTIONS
from .contracts import missing_inputs

# The agent answers with `### tests/test_x.py` headings, each followed by a ```python fenced block.
_FILE = re.compile(r"^###\s+(\S+\.py)[ \t]*\n+```[^\n]*\n(.*?)\n```", re.MULTILINE | re.DOTALL)
# the same heading in any shape, and the marks of a code block
_FILE_HEADING = re.compile(r"^###\s+(\S*\.py\b.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")
# only `tests/test_<name>.py`; no other folders
_SAFE_NAME = re.compile(r"^tests/test_[a-z0-9_]+\.py$")
# test case number in a file name such as test_tc_3_login.py
_FILE_NUMBER = re.compile(r"test_tc_(\d+)_")
# Generated tests may import only these; subprocess, socket, os, urllib and the like are refused.
ALLOWED_IMPORTS = frozenset(
    {"pytest", "re", "json", "math", "decimal", "datetime", "typing", "collections", "itertools", "string", "uuid"}
)
# Names a generated test may not use at all (called or not): they run code, reach files or open the object graph.
DENIED_NAMES = frozenset(
    {"open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "getattr", "setattr", "delattr",
     "vars", "type", "dir", "breakpoint", "importlib"}
)
# Attributes a generated test may not use: `pytest.importorskip("os")` imports any module by name.
DENIED_ATTRIBUTES = frozenset({"importorskip"})
# Dunder attributes and names are refused except these two.
ALLOWED_DUNDERS = frozenset({"__name__", "__doc__"})
# A step that is only a comment: the test would check a page that was never reached.
_COMMENTED_STEP = re.compile(rf"^\s*#.*\bapp\.({'|'.join(ACTIONS)})\(", re.MULTILINE)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _is_dunder(name: str) -> bool:
    """True for dunder names that a generated test may not touch (everything except `__name__`, `__doc__`)."""
    return name.startswith("__") and name.endswith("__") and name not in ALLOWED_DUNDERS


def _found_files(output: str) -> list[tuple[str, str]]:
    """Every `(path, source)` of the answer in order. A bare file name gets the folder `tests/`: `run-tests` looks only there."""
    found = [(m.group(1), m.group(2)) for m in _FILE.finditer(output.replace("\r\n", "\n").replace("\r", "\n"))]
    return [(path if "/" in path else f"tests/{path}", source) for path, source in found]


def extract_files(output: str) -> dict[str, str]:
    """Pull `{path: source}` out of the autotests answer (one fenced block per `### path.py` heading)."""
    return dict(_found_files(output))


def _file_headings(output: str) -> list[str]:
    """The `### ...py` headings outside code blocks, also those without a readable block."""
    headings, fence = [], ""
    for line in output.splitlines():
        mark = _FENCE.match(line)
        if mark and fence in ("", mark.group(1)):
            fence = "" if fence else mark.group(1)
        elif not fence and (heading := _FILE_HEADING.match(line)):
            headings.append(heading.group(1).strip())
    return headings


def _lost_files(output: str) -> list[str]:
    """Problems with files that would not be written: a heading without its code right after it, or a path used twice."""
    paths = [path for path, _ in _found_files(output)]
    issues = [f"{path}: the file appears more than once" for path in dict.fromkeys(paths) if paths.count(path) > 1]
    headings = _file_headings(output)
    if len(headings) > len(paths):
        lost = [h for h in headings if (h if "/" in h else f"tests/{h}") not in paths] or headings
        issues += [f"{h[:80]}: no code found: the heading is only the path, and the ```python block stands right after it" for h in lost]
    return issues


def validate(output: str) -> list[str]:
    """Static checks only: the generated code is never executed here. A heuristic filter, not a sandbox.

    Returns a list of problems (empty = fine) covering file names, syntax, naming of tests, allowed imports,
    forbidden calls, always-true asserts and the `Covers: R-n` docstring that ties a test to a requirement."""
    files = extract_files(output)
    if not files:
        return ["no test files found: use `### tests/test_<name>.py` followed by a ```python block"]
    issues = _lost_files(output)
    for path, source in files.items():
        if not _SAFE_NAME.match(path) or ".." in PurePosixPath(path).parts:
            issues.append(f"unsafe or badly named file '{path}' (use tests/test_<name>.py)")
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            issues.append(f"{path}: syntax error at line {exc.lineno}: {exc.msg}")
            continue
        tests = [n for n in ast.walk(tree) if isinstance(n, _FUNCTIONS) and n.name.startswith("test_")]
        if not tests:
            issues.append(f"{path}: no test_* function")
            continue
        issues.extend(_check_source(path, tree, tests))
        if (step := _COMMENTED_STEP.search(source)):
            issues.append(f"{path}: `app.{step.group(1)}(...)` is only a comment: write the call as code")
    return issues


def _check_source(path: str, tree: ast.AST, tests: list[ast.FunctionDef | ast.AsyncFunctionDef]) -> list[str]:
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
        if isinstance(node, ast.ImportFrom) and any(a.name in DENIED_ATTRIBUTES for a in node.names):
            issues.append(f"{path}: line {node.lineno}: importing '{', '.join(DENIED_ATTRIBUTES)}' is not allowed")
        if isinstance(node, ast.Name) and (node.id in DENIED_NAMES or _is_dunder(node.id)):
            issues.append(f"{path}: line {node.lineno}: use of '{node.id}' is not allowed in a generated test")
        if isinstance(node, ast.Attribute) and (node.attr in DENIED_ATTRIBUTES or _is_dunder(node.attr)):
            issues.append(f"{path}: line {node.lineno}: attribute '{node.attr}' is not allowed in a generated test")
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Constant) and node.test.value:
            issues.append(f"{path}: line {node.lineno}: `assert <constant>` always passes; check the expected result")
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Tuple) and node.test.elts:
            issues.append(f"{path}: line {node.lineno}: `assert (a, b)` is a non-empty tuple and always passes")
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


# Name of the human-readable list of gaps, written next to the test files.
MISSING_FILE = "MISSING.md"


def render_missing(items: list[tuple[str, str]]) -> str:
    """The text of `MISSING.md`: what the tests lacked and which cases depend on it, or `nothing missing`."""
    if not items:
        return (
            "# Missing inputs\n\n"
            "Nothing missing: the requirements gave the autotests agent everything its tests use.\n\n"
            "This does not make the tests runnable by itself. They were never executed here; run them in a "
            "throwaway environment and review them first.\n"
        )
    lines = [
        "# Missing inputs",
        "",
        "The requirements did not contain the values below, so the generated tests do not invent them. Each dependent",
        "test reads the value through `app.setting(\"<name>\")` and skips itself with a clear reason while it is empty.",
        "",
        "## What to provide",
        "",
        "| # | Needed | Used by |",
        "|---|--------|---------|",
    ]
    lines += [f"| {n} | {what.replace('|', '/')} | {used.replace('|', '/')} |" for n, (what, used) in enumerate(items, 1)]
    lines += [
        "",
        "## How to provide it",
        "",
        "1. Pass a value to `qa-agent-pipeline run-tests` with `--setting name=value`, or in the variable `R2T_SETTING_<NAME>` (better for passwords);",
        "   a test gets it from `app.setting(name)`.",
        "2. Or add the missing facts to the requirements and run the pipeline again.",
        "3. Until then the tests that need a value only skip, and they are not a proof of anything.",
        "",
    ]
    return "\n".join(lines)


def write_missing(output: str, run_dir: Path) -> Path:
    """Write `<run_dir>/autotests/MISSING.md` from the answer's `Missing inputs` section (always, even for `none`)."""
    target = run_dir / "autotests" / MISSING_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_missing(missing_inputs(output) or []), encoding="utf-8")
    return target
