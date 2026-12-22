"""Optional step after a run: execute the generated pytest files inside a throwaway Docker container.

Role in the flow: `req2test run-tests <run folder>`. The pipeline itself never executes generated code; this step is a
separate, explicit command. The container has no network, a read-only root, no capabilities, a memory, CPU and process
limit and a time limit, runs as an unprivileged user, and sees only a read-only copy of the tests plus a small harness
(`conftest.py`) that provides the `app` fixture. The harness makes the outcome honest: a test that needs a value that was
not supplied is reported as `missing-input`, a test that calls a helper the agent only sketched is reported as `draft`,
and only the rest counts as `passed` or `failed`. Writes `test-run.json` and `test-run.md` into the run folder.
Called by `cli.py`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path

from .autotests import validate
from .connectors.errors import ConfigError
from .connectors.http import redact

IMAGE = "req2test-runner:1"
# Built from this text on `--build`, so no file has to ship next to the package. pytest is installed at build time only.
DOCKERFILE = """FROM python:3.13-slim
RUN pip install --no-cache-dir pytest==9.2.0 && useradd --uid 10001 --no-create-home runner
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
"""
# The `app` fixture the generated tests expect: settings come from the environment, helpers are not implemented.
HARNESS = '''"""Harness for generated tests: `app.setting(name)` reads R2T_SETTING_<NAME>; any other helper is a draft."""
import os

import pytest


class App:
    def setting(self, name):
        return os.environ.get("R2T_SETTING_" + name.upper()) or None

    def __getattr__(self, name):
        raise NotImplementedError(f"app.{name} is a draft helper that is not implemented")


@pytest.fixture
def app():
    return App()
'''
MAX_OUTPUT = 64_000  # characters of container output kept
_LINE = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b\s*(.*)$")
_STATES = ("passed", "failed", "draft", "missing-input", "skipped", "error")

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _classify(kind: str, rest: str) -> tuple[str, str, str]:
    """Map one pytest summary line to (test id, state, detail)."""
    if kind == "SKIPPED":
        m = re.match(r"\[\d+\]\s+(\S+?):\d+:\s*(.*)", rest)
        where, reason = (m.group(1), m.group(2)) if m else (rest, "")
        return where, ("missing-input" if reason.startswith("missing input") else "skipped"), reason
    test, _, detail = rest.partition(" - ")
    if kind == "PASSED":
        return test, "passed", ""
    if "NotImplementedError" in detail and "draft helper" in detail:
        return test, "draft", detail
    return test, ("error" if kind == "ERROR" else "failed"), detail


def parse_summary(output: str) -> list[dict]:
    """Read pytest's `-rA` short summary into `[{"test", "state", "detail"}]`."""
    results = []
    for line in output.splitlines():
        m = _LINE.match(line.strip())
        if m and m.group(1) not in ("XFAIL", "XPASS"):
            test, state, detail = _classify(m.group(1), m.group(2))
            results.append({"test": test, "state": state, "detail": detail[:300]})
    return results


def _docker(docker: str, run: Runner, *args: str, timeout: int | None = None, stdin: str | None = None):
    try:
        return run([docker, *args], capture_output=True, text=True, timeout=timeout, input=stdin)
    except FileNotFoundError:
        raise ConfigError("docker was not found: install Docker to run the generated tests") from None


def ensure_image(docker: str = "docker", run: Runner = subprocess.run, build: bool = False) -> None:
    """Make sure the runner image exists; build it (needs network once) when `build` is set, else explain how."""
    if _docker(docker, run, "image", "inspect", IMAGE, timeout=60).returncode == 0:
        return
    if not build:
        raise ConfigError(f"image {IMAGE} not found: run `req2test run-tests <run> --build` once to build it")
    done = _docker(docker, run, "build", "-t", IMAGE, "-", timeout=600, stdin=DOCKERFILE)
    if done.returncode != 0:
        raise ConfigError(f"image build failed: {(done.stderr or '').strip()[-300:]}")


def run_tests(
    run_dir: str | Path, *, settings: dict[str, str] | None = None, timeout: int = 120, build: bool = False,
    docker: str = "docker", run: Runner = subprocess.run,
) -> dict:
    """Run `<run_dir>/autotests/tests` in a container and write test-run.json / test-run.md. Returns the result dict.

    Refuses a run that did not finish or whose test files no longer pass the static filter (someone may have edited them)."""
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8")) if (run_dir / "run.json").is_file() else {}
    if meta.get("status") != "done":
        raise ConfigError(f"run status is {meta.get('status', 'unknown')!r}, not 'done': nothing to execute")
    tests_dir = run_dir / "autotests" / "tests"
    files = sorted(tests_dir.glob("test_*.py")) if tests_dir.is_dir() else []
    if not files:
        raise ConfigError(f"no generated tests in {tests_dir}")
    again = "\n\n".join(f"### tests/{f.name}\n```python\n{f.read_text(encoding='utf-8').rstrip()}\n```" for f in files)
    if (issues := validate(again)):
        raise ConfigError("generated tests no longer pass the static filter: " + "; ".join(issues[:3]))
    settings = settings or {}
    for name in settings:
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            raise ConfigError(f"setting name {name!r} must use letters, digits and underscores only")
    ensure_image(docker, run, build)

    name = "r2t-" + uuid.uuid4().hex[:12]
    timed_out = False
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        (work / "tests").mkdir(parents=True)
        for f in files:
            shutil.copy(f, work / "tests" / f.name)
        (work / "conftest.py").write_text(HARNESS, encoding="utf-8")
        cmd = [
            "run", "--rm", "--name", name, "--network", "none", "--read-only", "--tmpfs", "/tmp:size=16m",
            "--memory", "256m", "--cpus", "1", "--pids-limit", "128", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "-e", "COLUMNS=400", "-v", f"{work}:/work:ro", "-w", "/work",
        ]
        for key, value in settings.items():
            cmd += ["-e", f"R2T_SETTING_{key.upper()}={value}"]
        cmd += [IMAGE, "python", "-m", "pytest", "-q", "-rA", "--tb=line", "-p", "no:cacheprovider", "tests"]
        try:
            done = _docker(docker, run, *cmd, timeout=timeout)
            output, code = (done.stdout or "") + (done.stderr or ""), done.returncode
        except subprocess.TimeoutExpired:
            timed_out, output, code = True, "", None
            _docker(docker, run, "rm", "-f", name, timeout=60)
    output = redact(output, tuple(settings.values()))[:MAX_OUTPUT]
    results = parse_summary(output)
    counts = {s: sum(1 for r in results if r["state"] == s) for s in _STATES}
    data = {
        "image": IMAGE, "timeout_seconds": timeout, "timed_out": timed_out, "exit_code": code,
        "counts": counts, "results": results, "output_tail": output[-2000:],
    }
    (run_dir / "test-run.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    (run_dir / "test-run.md").write_text(render(data), encoding="utf-8")
    return data


def render(data: dict) -> str:
    """Markdown summary of a test run; states what the numbers do and do not mean."""
    c = data["counts"]
    lines = [
        "# Test run", "",
        f"Executed in a throwaway container (`{data['image']}`: no network, read-only, limited memory, CPU and time).", "",
        f"- passed: {c['passed']}", f"- failed: {c['failed']}", f"- error: {c['error']}",
        f"- draft helper not implemented: {c['draft']}", f"- missing input: {c['missing-input']}", f"- skipped: {c['skipped']}",
    ]
    if data["timed_out"]:
        lines.append(f"- **timed out after {data['timeout_seconds']} s**")
    lines += ["", "| Test | State | Detail |", "|---|---|---|"]
    lines += [f"| {r['test']} | {r['state']} | {r['detail'].replace('|', '/')} |" for r in data["results"]]
    lines += ["", "Only `passed` and `failed` say something about the checked behaviour. `draft` and `missing-input` mean the test "
              "cannot judge anything yet; see `autotests/MISSING.md`. Without a network the container cannot reach a real system, "
              "so a passing test here proves the skeleton, not the product."]
    return "\n".join(lines) + "\n"


def exit_code(data: dict) -> int:
    """0 when nothing failed or errored and the run did not time out, else 1."""
    return 1 if data["timed_out"] or data["counts"]["failed"] or data["counts"]["error"] else 0
