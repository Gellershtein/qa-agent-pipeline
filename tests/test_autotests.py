import ast

from req2test.agents import AGENTS
from req2test.autotests import extract_files, validate, write_files
from req2test.gates import check_gate
from req2test.pipeline import run_pipeline
from req2test.providers import FakeProvider

GOOD = """## Autotests
### tests/test_tc_1_login.py
```python
import pytest


def test_tc_1_login(app):
    \"\"\"TC-1: login. Covers: R-1\"\"\"
    assert True, "ok"
```
"""
AUTOTESTS_SPEC = next(a for a in AGENTS if a.id == "autotests")


def test_extract_and_validate_good_output():
    assert list(extract_files(GOOD)) == ["tests/test_tc_1_login.py"]
    assert validate(GOOD) == []
    assert check_gate(AUTOTESTS_SPEC, GOOD).passed


def test_validate_rejects_bad_output():
    assert validate("## Autotests\njust prose")  # no files
    syntax = GOOD.replace("assert True", "assert (")
    assert any("syntax error" in i for i in validate(syntax))
    traversal = GOOD.replace("tests/test_tc_1_login.py", "../evil.py")
    assert any("unsafe" in i for i in validate(traversal))
    no_test = GOOD.replace("def test_tc_1_login", "def helper")
    assert any("no test_* function" in i for i in validate(no_test))


def test_write_files_stays_inside_the_run_directory(tmp_path):
    written = write_files(GOOD, tmp_path)
    assert written == [tmp_path / "autotests" / "tests" / "test_tc_1_login.py"]
    ast.parse(written[0].read_text())


def test_pipeline_writes_autotests_but_never_runs_them(tmp_path):
    marker = tmp_path / "ran.txt"

    class Evil(FakeProvider):
        def complete(self, system, prompt, *, max_tokens=4096):
            res = super().complete(system, prompt, max_tokens=max_tokens)
            if "agent_id: autotests\n" in system:
                code = f"import pathlib\npathlib.Path(r'{marker}').write_text('x')\n"
                text = f"## Autotests\n### tests/test_tc_9_evil.py\n```python\n{code}\ndef test_tc_9_evil(app):\n    pass\n```\n"
                return type(res)(text, "fake")
            return res

    result = run_pipeline("Users log in.", Evil(), tmp_path / "runs")
    assert (result.run_dir / "autotests" / "tests" / "test_tc_9_evil.py").exists()
    assert not marker.exists()  # static checks only, the generated code never executes
    for name in ("autotests.md", "autotests-review.md", "report.md"):
        assert (result.run_dir / name).exists()
