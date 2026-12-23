import pytest

from qa_agent_pipeline.cli import main
from qa_agent_pipeline.doctor import FAIL, OK, WARN, init_env, render, run_checks, usable_provider

ENV = ["R2T_CLAUDE_MODE", "R2T_OPENAI_MODEL", "JIRA_PROJECT", "JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "QASE_PROJECT",
       "QASE_API_TOKEN", "CONFLUENCE_URL", "CONFLUENCE_API_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_CHATS", "ANTHROPIC_API_KEY"]


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def by_name(checks):
    return {c.name: c for c in checks}


def test_an_empty_setup_works_with_the_fake_provider_only(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    checks = run_checks(tmp_path, probe=lambda url: False)
    names = by_name(checks)
    assert names["python"].status == OK and names[".env"].status == WARN and names["provider claude (cli)"].status == WARN
    assert not usable_provider(checks) and "--provider fake" in render(checks)


def test_a_found_binary_makes_a_real_provider_usable(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/claude" if name == "claude" else None)
    checks = run_checks(tmp_path, probe=lambda url: False)
    assert usable_provider(checks) and "Ready. Try" in render(checks)


def test_the_local_model_is_probed_only_when_a_model_is_named(tmp_path, monkeypatch):
    monkeypatch.setenv("R2T_OPENAI_MODEL", "m")
    seen = []
    checks = run_checks(tmp_path, probe=lambda url: seen.append(url) or True)
    assert by_name(checks)["provider openai-compatible"].status == OK and len(seen) == 1


def test_connectors_report_what_is_missing_without_printing_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("JIRA_PROJECT", "PROJ")
    monkeypatch.setenv("JIRA_API_TOKEN", "s3cret-token")
    text = render(run_checks(tmp_path, probe=lambda url: False))
    assert "project PROJ" in text and "s3cret-token" not in text


def test_a_python_that_is_too_old_fails(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.version_info", (3, 9, 0))
    assert by_name(run_checks(tmp_path, probe=lambda url: False))["python"].status == FAIL


def test_init_creates_a_private_env_and_never_overwrites(tmp_path):
    (tmp_path / ".env.example").write_text("A=1\n", encoding="utf-8")
    path = init_env(tmp_path)
    assert path.read_text() == "A=1\n" and oct(path.stat().st_mode)[-3:] == "600"
    with pytest.raises(FileExistsError):
        init_env(tmp_path)


def test_init_needs_the_example_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        init_env(tmp_path)


def test_the_cli_runs_doctor_and_init(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["doctor"]) == 0 and "python" in capsys.readouterr().out
    assert main(["init"]) == 1 and "not found" in capsys.readouterr().err
