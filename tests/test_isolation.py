"""The suite must not pick up the developer's `.env`: it may name a real judge and hold real tokens."""
import os

from qa_agent_pipeline.cli import main


def test_cli_ignores_the_dotenv_file_during_tests(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("R2T_JUDGE=claude\nQASE_API_TOKEN=x\n")
    assert main(["providers"]) == 0
    assert "R2T_JUDGE" not in os.environ and "QASE_API_TOKEN" not in os.environ
