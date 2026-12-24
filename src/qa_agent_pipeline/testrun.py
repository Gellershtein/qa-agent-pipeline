"""Optional step after a run: execute the generated pytest files inside a throwaway Docker container.

Role in the flow: `qa-agent-pipeline run-tests <run folder>`. The pipeline itself never executes generated code; this step is a
separate, explicit command. The container has no network, a read-only root, no capabilities, a memory, CPU and process
limit and a time limit, runs as an unprivileged user, and sees only a read-only copy of the tests plus a small harness
(`conftest.py`) that provides the `app` fixture. The harness makes the outcome honest: a test that needs a value that was
not supplied is reported as `missing-input`, a test that calls a helper the agent only sketched is reported as `draft`,
and only the rest counts as `passed` or `failed`. With an address (`--url`) the actions of a test are carried out by a browser on
the host, see `browser`; the container still has no network and only a pipe to it, and a step that could not be done is `blocked`. Writes `test-run.json` and `test-run.md` into the run folder.
Called by `cli.py`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from .autotests import validate
from .browser import ACTIONS, check_url, open_session, serve
from .connectors.errors import ConfigError
from .connectors.http import redact

IMAGE = "qa-agent-pipeline-runner:1"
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
# With a browser: the test process talks to the host through its own stdin and stdout, which pytest and the tests do not get.
BROWSER_HARNESS = '''"""Harness for generated tests: every action of `app` is a request to the browser on the host."""
import json
import os

import pytest

_IN, _OUT = (os.fdopen(int(n), mode) for n, mode in zip(os.environ.pop("R2T_CHANNEL").split(","), ("r", "w")))


class StepError(Exception):
    pass


def _ask(action, *args):
    _OUT.write(json.dumps({"do": action, "args": args}) + "\\n")
    _OUT.flush()
    reply = json.loads(_IN.readline() or '{"error": "the browser is gone"}')
    if "error" in reply:
        raise StepError(f"app.{action}({', '.join(map(repr, args[:1]))}): {reply['error']}")
    return reply["ok"]


class App:
    def setting(self, name):
        return os.environ.get("R2T_SETTING_" + name.upper()) or None

    def __getattr__(self, name):
        if name in ACTIONS:
            return lambda *args: _ask(name, *args)
        raise NotImplementedError(f"app.{name} is a draft helper that is not implemented")


ACTIONS = frozenset(%r)


@pytest.fixture
def app(request):
    _ask("begin", request.node.name)
    yield App()
    _ask("end")
''' % (sorted(ACTIONS),)
BROWSER_MAIN = '''import os
import sys

import pytest

replies, requests = os.dup(0), os.dup(1)
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
os.dup2(2, 1)  # the report of pytest goes to stderr
os.environ["R2T_CHANNEL"] = f"{replies},{requests}"
sys.exit(pytest.main(sys.argv[1:]))
'''
SHOTS = "test-run"  # folder in the run with a picture of the last page of every test
_LINE = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b\s*(.*)$")
_STATES = ("passed", "failed", "blocked", "draft", "missing-input", "skipped", "error")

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
    if "StepError" in detail:
        return test, "blocked", detail.partition("StepError: ")[2] or detail
    return test, ("error" if kind == "ERROR" else "failed"), detail


def parse_summary(output: str, clean: Callable[[str], str] = str) -> list[dict]:
    """Read pytest's `-rA` short summary into `[{"test", "state", "detail"}]`; `times` is added when pytest folded several skipped tests into a line.

    `clean` removes secrets from the texts. It comes after the state is read, so a value such as `FAIL` cannot hide a failure."""
    results = []
    for line in output.splitlines():
        m = _LINE.match(line.strip())
        if m and m.group(1) not in ("XFAIL", "XPASS"):
            test, state, detail = _classify(m.group(1), m.group(2))
            result = {"test": clean(test), "state": state, "detail": clean(detail)[:300]}
            folded = re.match(r"\[(\d{1,6})\]", m.group(2)) if m.group(1) == "SKIPPED" else None
            if folded and int(folded.group(1)) > 1:
                result["times"] = int(folded.group(1))
            results.append(result)
    return results


def settings_from_env() -> dict[str, str]:
    """Values for `app.setting(name)` from the variables R2T_SETTING_<NAME>, so that a password is not typed into a command line."""
    prefix = "R2T_SETTING_"
    return {name.removeprefix(prefix).lower(): value for name, value in os.environ.items() if name.startswith(prefix) and value}


# a value that signs a person in: `username`, `locked_password`; selectors and other data are not asked for
_CREDENTIAL = re.compile(r"(?:[a-z0-9]+_)*(?:username|user|login|email|password|token|pin)")
MAX_CREDENTIALS = 6


def credentials_needed(run_dir: str | Path) -> tuple[str, ...]:
    """Names of the settings for signing in that the generated tests read, user names before passwords.

    A test may pass the name through a variable; then every quoted word of this file that looks like such a name counts."""
    names: set[str] = set()
    for path in sorted((Path(run_dir) / "autotests" / "tests").glob("test_*.py")):
        code = path.read_text(encoding="utf-8")
        direct = re.findall(r"app\.setting\(\s*[\"']([^\"']+)[\"']", code)
        through_variable = re.findall(r"[\"']([a-z0-9_]+)[\"']", code) if re.search(r"app\.setting\(\s*[a-z_]", code) else []
        names.update(n for n in [*direct, *through_variable] if _CREDENTIAL.fullmatch(n))
    return tuple(sorted(names, key=lambda n: (n.endswith(("password", "token", "pin")), n))[:MAX_CREDENTIALS])


def _docker(docker: str, run: Runner, *args: str, timeout: int | None = None, stdin: str | None = None):
    try:
        return run([docker, *args], capture_output=True, text=True, timeout=timeout, input=stdin)
    except FileNotFoundError:
        raise ConfigError("docker was not found: install Docker to run the generated tests") from None


def ensure_image(docker: str = "docker", run: Runner = subprocess.run, build: bool = False) -> None:
    """Make sure the runner image exists; build it (needs network once) when `build` is set, else explain how."""
    # the list, not `image inspect`: Docker Desktop that was idle denies an image it has until the images are listed
    found = _docker(docker, run, "image", "ls", "-q", IMAGE, timeout=60)
    if found.returncode == 0 and found.stdout.strip():
        return
    if found.returncode != 0:
        raise ConfigError(f"Docker does not answer, is it running? {found.stderr.strip()[-200:]}")
    if not build:
        raise ConfigError(f"image {IMAGE} not found: run `qa-agent-pipeline run-tests <run> --build` once to build it")
    done = _docker(docker, run, "build", "-t", IMAGE, "-", timeout=600, stdin=DOCKERFILE)
    if done.returncode != 0:
        raise ConfigError(f"image build failed: {(done.stderr or '').strip()[-300:]}")


def _with_browser(cmd: list[str], url: str, shots: Path, timeout: int, stop: Callable[[], object], popen=subprocess.Popen,
                  browser=open_session) -> tuple[str, int | None, bool]:
    """Start the container, serve its requests from a browser and return (report, exit code, timed out)."""
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        stop()

    with browser(url, shots) as session, tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as report:
        try:
            process = popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=report, text=True)
        except FileNotFoundError:
            raise ConfigError("docker was not found: install Docker to run the generated tests") from None
        timer = threading.Timer(timeout, expire)
        timer.start()
        try:
            serve(session, process.stdout, process.stdin)
            code = process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            expire()
            code = process.wait(timeout=60)
        finally:
            timer.cancel()
            if process.poll() is None:
                stop()
                process.kill()
        report.seek(0)
        return report.read(), None if expired.is_set() else code, expired.is_set()


def run_tests(
    run_dir: str | Path, *, settings: dict[str, str] | None = None, timeout: int = 120, build: bool = False,
    docker: str = "docker", run: Runner = subprocess.run, url: str = "", in_browser: Callable = _with_browser,
) -> dict:
    """Run `<run_dir>/autotests/tests` in a container and write test-run.json / test-run.md. Returns the result dict.

    Refuses a run that did not finish or whose test files no longer pass the static filter (someone may have edited them).
    With `url` the actions of the tests are carried out in a browser on that site."""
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
    settings = dict(settings or {})
    if url:
        settings.setdefault("base_url", check_url(url))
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
        (work / "conftest.py").write_text(BROWSER_HARNESS if url else HARNESS, encoding="utf-8")
        (work / "main.py").write_text(BROWSER_MAIN, encoding="utf-8")
        cmd = [
            "run", *(["-i"] if url else []), "--rm", "--name", name, "--network", "none", "--read-only", "--tmpfs", "/tmp:size=16m",
            "--memory", "256m", "--cpus", "1", "--pids-limit", "128", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "-e", "COLUMNS=400", "-v", f"{work}:/work:ro", "-w", "/work",
        ]
        for key, value in settings.items():
            cmd += ["-e", f"R2T_SETTING_{key.upper()}={value}"]
        cmd += [IMAGE, "python", *(["main.py"] if url else ["-m", "pytest"]), "-q", "-rA", "--tb=line", "-p", "no:cacheprovider", "tests"]
        try:
            if url:
                shutil.rmtree(run_dir / SHOTS, ignore_errors=True)
                output, code, timed_out = in_browser(
                    [docker, *cmd], url, run_dir / SHOTS, timeout, lambda: _docker(docker, run, "rm", "-f", name, timeout=60))
            else:
                done = _docker(docker, run, *cmd, timeout=timeout)
                output, code = (done.stdout or "") + (done.stderr or ""), done.returncode
        except subprocess.TimeoutExpired:
            timed_out, output, code = True, "", None
            _docker(docker, run, "rm", "-f", name, timeout=60)
    known = tuple(v for k, v in settings.items() if k != "base_url" or not url)
    results = parse_summary(output, lambda text: redact(text, known))
    output = redact(output, known)
    counts = {s: sum(r.get("times", 1) for r in results if r["state"] == s) for s in _STATES}
    data = {
        "image": IMAGE, "url": url, "timeout_seconds": timeout, "timed_out": timed_out, "exit_code": code,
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
        f"Executed in a throwaway container (`{data['image']}`: no network, read-only, limited memory, CPU and time).",
        *([f"The steps were done in a browser on {data['url']}; `{SHOTS}/` has the last page of every test."] if data.get("url") else []), "",
        f"- passed: {c['passed']}", f"- failed: {c['failed']}", f"- blocked, a step could not be done: {c.get('blocked', 0)}", f"- error: {c['error']}",
        f"- draft helper not implemented: {c['draft']}", f"- missing input: {c['missing-input']}", f"- skipped: {c['skipped']}",
    ]
    if data["timed_out"]:
        lines.append(f"- **timed out after {data['timeout_seconds']} s**")
    elif not executed(data):
        lines.append(f"- **the tests did not run**: there is no result, exit code {data.get('exit_code')}")
        lines += ["", "```", data.get("output_tail", "").strip()[-1000:], "```"]
    lines += ["", "| Test | State | Detail |", "|---|---|---|"]
    for r in data["results"]:
        times = f" ({r['times']} times)" if r.get("times") else ""
        lines.append(f"| {r['test']} | {r['state']} | {r['detail'].replace('|', '/')}{times} |")
    lines += ["", "Only `passed` and `failed` say something about the checked behaviour. `draft` and `missing-input` mean the test "
              "cannot judge anything yet; see `autotests/MISSING.md`."]
    if data.get("url"):
        lines += ["A failed test is a lead, not yet a defect: check the test and its picture first. `blocked` means that an element was not "
                  "there: the product or the selector is wrong."]
    else:
        lines += ["Without a network the container cannot reach a real system, so a passing test here proves the skeleton, not the product."]
    return "\n".join(lines) + "\n"


def executed(data: dict) -> bool:
    """Did the tests give any result? A container that was killed or never started gives none."""
    return bool(data["results"])


def exit_code(data: dict) -> int:
    """0 when the tests ran to the end and nothing failed or errored, else 1.

    pytest ends with 1 also for drafts and missing inputs, so 0 and 1 are both a finished run; any other code is not, and neither
    is a 1 that no result explains."""
    if not executed(data) or data["exit_code"] not in (0, 1):
        return 1
    if data["exit_code"] == 1 and not any(data["counts"].get(s) for s in ("failed", "error", "blocked", "draft", "missing-input")):
        return 1
    return 1 if data["timed_out"] or data["counts"]["failed"] or data["counts"]["error"] or data["counts"].get("blocked") else 0
