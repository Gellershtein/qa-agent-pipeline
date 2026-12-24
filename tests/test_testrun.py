import json
import subprocess
import sys
from contextlib import contextmanager

import pytest

from qa_agent_pipeline.connectors.errors import ConfigError
from qa_agent_pipeline.testrun import BROWSER_HARNESS, BROWSER_MAIN, DOCKERFILE, IMAGE, exit_code, parse_summary, render, run_tests, settings_from_env

TEST = '''import pytest


def test_tc_1_login(app):
    """TC-1: login works. Covers: R-1"""
    if not app.setting("base_url"):
        pytest.skip("missing input: base_url (see MISSING.md)")
    assert app.dashboard_is_open(), "the dashboard opens"
'''


def make_run(tmp_path, status="done", source=TEST):
    (tmp_path / "autotests" / "tests").mkdir(parents=True)
    (tmp_path / "autotests" / "tests" / "test_tc_1_login.py").write_text(source, encoding="utf-8")
    (tmp_path / "run.json").write_text(json.dumps({"status": status}), encoding="utf-8")
    return tmp_path


class FakeDocker:
    """Records docker calls; `pytest_output` is what the container prints."""

    def __init__(self, pytest_output="", image_present=True, timeout=False):
        self.calls, self.output, self.image_present, self.timeout = [], pytest_output, image_present, timeout

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[1] == "image":
            return subprocess.CompletedProcess(cmd, 0, "a3f0\n" if self.image_present else "", "")
        if cmd[1] == "build":
            self.image_present = True
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[1] == "run" and self.timeout:
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, self.output, "")

    def run_cmd(self):
        return next(c for c, _ in self.calls if c[1] == "run")


SUMMARY = (
    "PASSED tests/test_a.py::test_ok\n"
    "FAILED tests/test_a.py::test_bad - AssertionError: nope\n"
    "FAILED tests/test_a.py::test_draft - NotImplementedError: app.x is a draft helper that is not implemented\n"
    "SKIPPED [1] tests/test_a.py:5: missing input: base_url (see MISSING.md)\n"
    "SKIPPED [1] tests/test_a.py:9: other reason\n"
    "ERROR tests/test_b.py - ImportError\n"
)


def test_summary_lines_are_classified():
    states = [r["state"] for r in parse_summary(SUMMARY)]
    assert states == ["passed", "failed", "draft", "missing-input", "skipped", "error"]


def test_container_is_locked_down_and_settings_are_passed(tmp_path):
    d = FakeDocker(SUMMARY)
    data = run_tests(make_run(tmp_path), settings={"base_url": "https://x.example.com"}, run=d)
    cmd = d.run_cmd()
    for flag in ("--network", "none", "--read-only", "--cap-drop", "ALL", "--memory", "--pids-limit", "no-new-privileges"):
        assert flag in cmd
    assert "R2T_SETTING_BASE_URL=https://x.example.com" in cmd
    assert next(a for a in cmd if a.endswith(":/work:ro"))
    assert data["counts"]["passed"] == 1 and data["counts"]["draft"] == 1
    assert (tmp_path / "test-run.json").is_file() and "# Test run" in (tmp_path / "test-run.md").read_text(encoding="utf-8")


def test_setting_values_are_redacted_from_stored_output(tmp_path):
    d = FakeDocker("PASSED tests/t.py::a\nFAILED tests/t.py::b - AssertionError: password hunter2secret rejected\n")
    run_tests(make_run(tmp_path), settings={"password": "hunter2secret"}, run=d)
    assert "hunter2secret" not in (tmp_path / "test-run.json").read_text(encoding="utf-8")
    assert "hunter2secret" not in (tmp_path / "test-run.md").read_text(encoding="utf-8")


def test_refuses_unfinished_runs_and_edited_tests(tmp_path):
    with pytest.raises(ConfigError, match="not 'done'"):
        run_tests(make_run(tmp_path / "a", status="escalated"), run=FakeDocker())
    evil = TEST.replace("import pytest", "import pytest\nimport os\nos.system('id')")
    with pytest.raises(ConfigError, match="static filter"):
        run_tests(make_run(tmp_path / "b", source=evil), run=FakeDocker())


def test_bad_setting_name_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="setting name"):
        run_tests(make_run(tmp_path), settings={"a b": "x"}, run=FakeDocker())


def test_missing_image_needs_build(tmp_path):
    with pytest.raises(ConfigError, match="--build"):
        run_tests(make_run(tmp_path), run=FakeDocker(image_present=False))
    d = FakeDocker(SUMMARY, image_present=False)
    run_tests(make_run(tmp_path / "b"), build=True, run=d)
    build = next(kw for c, kw in d.calls if c[1] == "build")
    assert build["input"] == DOCKERFILE and IMAGE in next(c for c, _ in d.calls if c[1] == "build")


def test_timeout_kills_the_container_and_fails_the_run(tmp_path):
    d = FakeDocker(timeout=True)
    data = run_tests(make_run(tmp_path), timeout=1, run=d)
    assert data["timed_out"] and exit_code(data) == 1
    assert any(c[1] == "rm" and "-f" in c for c, _ in d.calls)


def test_missing_docker_binary_is_a_config_error(tmp_path):
    def nope(*a, **k):
        raise FileNotFoundError

    with pytest.raises(ConfigError, match="docker was not found"):
        run_tests(make_run(tmp_path), run=nope)


def test_exit_code_and_render():
    ok = {"timed_out": False, "exit_code": 0, "results": [{"state": "passed"}], "counts": {"failed": 0, "error": 0}}
    for broken in ({"results": []}, {"exit_code": 137}, {"exit_code": 2}, {"timed_out": True, "exit_code": None}):
        assert exit_code({**ok, **broken}) == 1
    assert exit_code({**ok, "exit_code": 1, "counts": {"failed": 0, "error": 0, "draft": 1}}) == 0  # only drafts and missing inputs
    assert exit_code(ok) == 0 and exit_code({**ok, "counts": {"failed": 1, "error": 0}}) == 1
    text = render({"image": IMAGE, "timeout_seconds": 5, "timed_out": False,
                   "counts": {"passed": 1, "failed": 0, "error": 0, "draft": 0, "missing-input": 0, "skipped": 0}, "results": []})
    assert "proves the skeleton, not the product" in text


def test_docker_that_does_not_answer_is_not_a_missing_image(tmp_path):
    def down(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "Cannot connect to the Docker daemon")

    with pytest.raises(ConfigError, match="is it running"):
        run_tests(make_run(tmp_path), run=down)


def test_with_an_address_the_container_still_has_no_network(tmp_path):
    seen = {}

    def in_browser(cmd, url, shots, timeout, stop):
        seen.update(cmd=cmd, url=url, shots=shots)
        return "PASSED tests/a.py::test_a\nFAILED tests/a.py::test_b - conftest.StepError: app.click('x'): gone\n", 1, False

    data = run_tests(make_run(tmp_path), url="https://shop.example.com/", run=FakeDocker(), in_browser=in_browser)
    assert seen["cmd"][:3] == ["docker", "run", "-i"] and "none" in seen["cmd"] and "main.py" in seen["cmd"]
    assert seen["url"] == "https://shop.example.com/" and "R2T_SETTING_BASE_URL=https://shop.example.com/" in seen["cmd"]
    assert data["counts"]["blocked"] == 1 and data["results"][1]["detail"] == "app.click('x'): gone" and exit_code(data) == 1
    assert "a lead, not yet a defect" in (tmp_path / "test-run.md").read_text(encoding="utf-8")


def test_the_harness_talks_to_the_browser_over_its_own_pipe(tmp_path, monkeypatch):
    """The real harness and pytest in a child process, with a stand-in for the browser and without Docker."""
    from qa_agent_pipeline.testrun import _with_browser

    (tmp_path / "conftest.py").write_text(BROWSER_HARNESS)
    (tmp_path / "main.py").write_text(BROWSER_MAIN)
    (tmp_path / "test_tc_1_a.py").write_text(
        "def test_tc_1_a(app):\n    print('noise')\n    app.goto('/')\n    assert app.text('title') == 'Shop'\n\n\n"
        "def test_tc_1_b(app):\n    app.click('gone')\n\n\ndef test_tc_1_c(app):\n    app.send_mail()\n"
    )
    log = []

    class Page:
        def begin(self, test):
            log.append(test)

        def end(self):
            log.append("end")

        def do(self, action, args):
            log.append((action, *args))
            if action == "click":
                raise TimeoutError("Timeout 5000ms exceeded")
            return "Shop" if action == "text" else None

    @contextmanager
    def browser(url, shots):
        yield Page()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COLUMNS", "400")
    out, code, late = _with_browser([sys.executable, "main.py", "-q", "-rA", "--tb=line", "-p", "no:cacheprovider", "."],
                                    "https://shop.example.com", tmp_path, 30, lambda: None, browser=browser)
    assert [r["state"] for r in parse_summary(out)] == ["passed", "blocked", "draft"] and code == 1 and not late
    assert log == ["test_tc_1_a", ("goto", "/"), ("text", "title"), "end", "test_tc_1_b", ("click", "gone"), "end", "test_tc_1_c", "end"]


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("R2T_SETTING_PASSWORD", "x")
    monkeypatch.setenv("R2T_SETTING_EMPTY", "")
    assert settings_from_env() == {"password": "x"}


def test_a_long_output_keeps_its_summary(tmp_path):
    noise = "E   AssertionError: " + "x" * 200 + "\n"
    docker = FakeDocker(noise * 600 + SUMMARY)
    data = run_tests(make_run(tmp_path), run=docker)
    assert data["counts"]["failed"] == 1 and data["counts"]["passed"] == 1 and len(data["output_tail"]) == 2000


def test_a_container_that_gave_no_result_is_reported_as_not_run(tmp_path):
    data = run_tests(make_run(tmp_path), run=FakeDocker("docker: Error response from daemon"))
    text = (tmp_path / "test-run.md").read_text(encoding="utf-8")
    assert exit_code(data) == 1 and "the tests did not run" in text and "Error response from daemon" in text


def test_a_setting_that_looks_like_a_state_does_not_hide_a_failure(tmp_path):
    output = "PASSED tests/t.py::a\nFAILED tests/t.py::b - AssertionError: expected FAIL\n"
    data = run_tests(make_run(tmp_path), settings={"expected_status": "FAIL"}, run=FakeDocker(output))
    assert data["counts"]["failed"] == 1 and exit_code(data) == 1
    assert "FAIL" not in data["results"][1]["detail"] and "FAIL" not in data["output_tail"]


def test_a_value_at_the_cut_of_a_long_detail_is_redacted(tmp_path):
    output = f"FAILED tests/t.py::b - {'x' * 290} Zx9-demo-secret-77 rejected\n"
    run_tests(make_run(tmp_path), settings={"password": "Zx9-demo-secret-77"}, run=FakeDocker(output))
    assert "Zx9" not in (tmp_path / "test-run.json").read_text(encoding="utf-8")


def test_a_failure_code_without_a_reason_is_not_a_success():
    data = {"timed_out": False, "exit_code": 1, "results": [{"state": "passed"}], "counts": {"passed": 1, "failed": 0, "error": 0, "draft": 0}}
    assert exit_code(data) == 1 and exit_code({**data, "counts": {**data["counts"], "draft": 1}}) == 0


def test_skipped_parameters_are_counted_one_by_one(tmp_path):
    data = run_tests(make_run(tmp_path), run=FakeDocker("SKIPPED [3] tests/t.py:5: missing input: user\nPASSED tests/t.py::a\n"))
    assert data["counts"]["missing-input"] == 3 and data["counts"]["passed"] == 1 and len(data["results"]) == 2
    assert "missing input: user (3 times)" in (tmp_path / "test-run.md").read_text(encoding="utf-8")
