"""`qa-agent-pipeline evidence`: a picture of every published item, and no cleanup without it."""
import json
from contextlib import contextmanager

import pytest

import qa_agent_pipeline.cleanup as cleanup_mod
import qa_agent_pipeline.evidence as evidence
from qa_agent_pipeline.cleanup import cleanup_run
from qa_agent_pipeline.cli import main
from qa_agent_pipeline.connectors.errors import ConfigError


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://x.atlassian.net/")
    monkeypatch.delenv("QASE_APP_URL", raising=False)


@pytest.fixture
def run(tmp_path):
    receipt = {"jira": {"items": ["PROJ-2", "(exists) PROJ-9"], "history": [{"items": ["PROJ-1"]}]}, "qase": {"items": ["DEMO-1"]}}
    (tmp_path / "published.json").write_text(json.dumps(receipt))
    return tmp_path


class Camera:
    """Stands in for the browser: remembers the addresses and writes a small file; `land` changes where the page ended."""

    def __init__(self, land=None, fail_on=None):
        self.urls, self.land, self.fail_on = [], land, fail_on

    @contextmanager
    def __call__(self):
        def shot(url, key, path):
            if key == self.fail_on:
                raise ConfigError("no page")
            self.urls.append(url)
            path.write_bytes(b"png " + key.encode())
            return self.land or url
        yield shot


def test_every_created_item_is_captured_once(run):
    camera = Camera()
    assert evidence.capture(run, shots=camera) == {"jira": ["PROJ-1", "PROJ-2"], "qase": ["DEMO-1"]}
    assert camera.urls == ["https://x.atlassian.net/browse/PROJ-1", "https://x.atlassian.net/browse/PROJ-2", "https://app.qase.io/case/DEMO-1"]
    index = json.loads((run / "evidence" / "evidence.json").read_text())
    assert set(index["jira"]["PROJ-1"]) == {"url", "file", "sha256", "at"}
    assert "![DEMO-1](qase/DEMO-1.png)" in (run / "evidence" / "README.md").read_text()
    assert evidence.capture(run, shots=camera) == {} and len(camera.urls) == 3


def test_a_sign_in_page_is_not_evidence(run):
    with pytest.raises(ConfigError, match="id.example.com, sign in"):
        evidence.capture(run, shots=Camera(land="https://id.example.com/login"))
    assert not list(run.glob("evidence/**/*.png"))


def test_an_interrupted_capture_continues(run):
    with pytest.raises(ConfigError):
        evidence.capture(run, shots=Camera(fail_on="PROJ-2"))
    assert evidence.capture(run, shots=Camera()) == {"jira": ["PROJ-2"], "qase": ["DEMO-1"]}


def test_a_changed_picture_counts_as_missing(run):
    evidence.capture(run, shots=Camera())
    (run / "evidence" / "jira" / "PROJ-1.png").write_bytes(b"other")
    assert evidence.missing_evidence(run, {"jira": ["PROJ-1", "PROJ-2"]}) == ["jira PROJ-1"]


def test_cleanup_deletes_nothing_without_evidence(run, monkeypatch, capsys):
    monkeypatch.setattr(cleanup_mod.JiraTracker, "from_env", lambda *a, **k: pytest.fail("no service may be called"))
    assert main(["cleanup", str(run), "--from", "jira", "--apply"]) == 1
    assert "have no screenshot yet (jira PROJ-1, jira PROJ-2), nothing was deleted" in capsys.readouterr().err


@pytest.mark.parametrize("captured, need", [(True, True), (False, False)])
def test_cleanup_goes_on_with_evidence_or_an_explicit_refusal_of_it(run, monkeypatch, captured, need):
    if captured:
        evidence.capture(run, shots=Camera())
    deleted = []

    class Tracker:
        project_key = "PROJ"

        def delete_issues(self, keys, done):
            for key in keys:
                deleted.append(key)
                done(key)

    monkeypatch.setattr(cleanup_mod.JiraTracker, "from_env", lambda *a, **k: Tracker())
    cleanup_run(run, ("jira",), apply=True, need_evidence=need)
    assert deleted == ["PROJ-1", "PROJ-2"]
    if captured:  # the pictures outlive the items
        assert (run / "evidence" / "jira" / "PROJ-1.png").is_file()


def test_the_service_address_must_be_https(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "http://x.atlassian.net")
    with pytest.raises(ConfigError):
        evidence.item_url("jira", "PROJ-1")


def test_the_command_needs_a_run_or_a_sign_in(capsys):
    assert main(["evidence"]) == 1 and "--sign-in" in capsys.readouterr().err


def test_the_sign_in_window_is_an_ordinary_chrome_with_a_private_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("R2T_BROWSER_PROFILE", str(tmp_path / "profile"))
    monkeypatch.setattr(evidence, "_chrome", lambda: "chrome")
    commands = []
    evidence.sign_in(("jira", "qase"), run=lambda command, **k: commands.append(command))
    assert commands[0][0] == "chrome" and commands[0][-2:] == ["https://x.atlassian.net", "https://app.qase.io"]
    assert not any("remote-debugging" in part or "automation" in part for part in commands[0])
    assert (tmp_path / "profile").stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize("signed, says", [(True, "Screenshots: 3"), (False, "sign in once")])
def test_publishing_takes_the_screenshots_by_itself_after_the_first_sign_in(run, monkeypatch, capsys, signed, says):
    from qa_agent_pipeline import cli

    monkeypatch.setenv("R2T_BROWSER_PROFILE", str(run / "profile"))
    if signed:
        (run / "profile" / "Default").mkdir(parents=True)
    monkeypatch.setattr(evidence.capture, "__defaults__", (evidence.TARGETS, Camera()))
    cli._capture_published(run, ("jira", "qase"), applied=True)
    assert says in capsys.readouterr().out and (run / "evidence").exists() is signed


def test_a_failed_screenshot_does_not_fail_the_publish(run, monkeypatch, capsys):
    from qa_agent_pipeline import cli

    monkeypatch.setattr(evidence, "signed_in", lambda: True)
    monkeypatch.setattr(evidence.capture, "__defaults__", (evidence.TARGETS, Camera(fail_on="PROJ-2")))
    cli._capture_published(run, ("jira",), applied=True)
    assert "published, but the screenshots are not complete" in capsys.readouterr().err


def test_a_dry_run_takes_no_screenshots(run, capsys):
    from qa_agent_pipeline import cli

    cli._capture_published(run, ("jira",), applied=False)
    assert capsys.readouterr().out == "" and not (run / "evidence").exists()


def test_one_picture_shows_the_whole_list(run):
    seen = []

    def shot(url, keys, suite, path):
        seen.append((url, keys, suite))
        path.write_bytes(b"png")
        return url

    assert evidence.capture_list(run, "jira", shot) == run / "evidence" / "jira-list.png"
    assert evidence.capture_list(run, "qase", shot).is_file()
    assert seen[0] == ("https://x.atlassian.net/issues/?jql=key%20in%20%28PROJ-1%2CPROJ-2%29%20ORDER%20BY%20key%20ASC", ["PROJ-1", "PROJ-2"], "")
    assert seen[1] == ("https://app.qase.io/project/DEMO", ["DEMO-1"], f"qa-agent-pipeline {run.name}")


def test_the_list_uses_the_suite_of_the_receipt(run):
    (run / "published.json").write_text(json.dumps({"qase": {"items": ["DEMO-1"], "suite": "Regression"}}))
    evidence.capture_list(run, "qase", lambda url, keys, suite, path: path.write_text(suite) and url)
    assert (run / "evidence" / "qase-list.png").read_text() == "Regression"


def test_a_list_from_a_sign_in_page_is_refused(run):
    with pytest.raises(ConfigError, match="id.example.com, sign in"):
        evidence.capture_list(run, "jira", lambda url, keys, suite, path: path.write_bytes(b"x") and "https://id.example.com/")
    assert not (run / "evidence" / "jira-list.png").exists()
    (run / "published.json").write_text("{\"jira\": {\"items\": []}}")
    with pytest.raises(ConfigError, match="nothing was published"):
        evidence.capture_list(run, "jira", lambda *a: "")
