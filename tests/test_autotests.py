import ast

import pytest

from qa_agent_pipeline.agents import AGENTS
from qa_agent_pipeline.autotests import extract_files, validate, write_files
from qa_agent_pipeline.gates import HumanEscalation, check_gate
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider

GOOD = """## Autotests
### tests/test_tc_1_login.py
```python
import pytest


def test_tc_1_login(app):
    \"\"\"TC-1: login. Covers: R-1\"\"\"
    assert app.dashboard_is_open(), "ok"
```

## Missing inputs
none
"""
AUTOTESTS_SPEC = next(a for a in AGENTS if a.id == "autotests")


def test_extract_and_validate_good_output():
    assert list(extract_files(GOOD)) == ["tests/test_tc_1_login.py"]
    assert validate(GOOD) == []
    assert check_gate(AUTOTESTS_SPEC, GOOD).passed


def test_validate_rejects_bad_output():
    assert validate("## Autotests\njust prose")  # no files
    syntax = GOOD.replace("assert app.dashboard_is_open()", "assert (")
    assert any("syntax error" in i for i in validate(syntax))
    traversal = GOOD.replace("tests/test_tc_1_login.py", "../evil.py")
    assert any("unsafe" in i for i in validate(traversal))
    no_test = GOOD.replace("def test_tc_1_login", "def helper")
    assert any("no test_* function" in i for i in validate(no_test))


def test_write_files_stays_inside_the_run_directory(tmp_path):
    written = write_files(GOOD, tmp_path)
    assert written == [tmp_path / "autotests" / "tests" / "test_tc_1_login.py"]
    ast.parse(written[0].read_text())


def autotests_provider(code, name="test_tc_9_probe"):
    class Probe(FakeProvider):
        def complete(self, system, prompt, *, max_tokens=4096):
            res = super().complete(system, prompt, max_tokens=max_tokens)
            if "agent_id: autotests\n" in system:
                body = f'def {name}(app):\n    """TC-9: probe. Covers: R-1"""\n    assert app.ready(), "ready"\n'
                text = f"## Autotests\n### tests/{name}.py\n```python\n{code}\n{body}```\n\n## Missing inputs\nnone\n"
                return type(res)(text, "fake")
            return res

    return Probe()


def test_pipeline_writes_autotests_but_never_runs_them(tmp_path):
    # module-level code that would raise if the file were ever imported or executed
    result = run_pipeline("Users log in.", autotests_provider("assert False, 'executed'"), tmp_path / "runs")
    assert (result.run_dir / "autotests" / "tests" / "test_tc_9_probe.py").exists()
    for name in ("autotests.md", "autotests-review.md", "report.md"):
        assert (result.run_dir / name).exists()


def test_forbidden_imports_and_calls_stop_the_run_before_anything_is_written(tmp_path):
    for code in ("import subprocess", "import os", "from pathlib import Path", "open('x', 'w')", "eval('1')"):
        with pytest.raises(HumanEscalation):
            run_pipeline("Users log in.", autotests_provider(code), tmp_path / "runs")
    assert not list(tmp_path.rglob("autotests"))


def test_generated_tests_must_really_assert_and_follow_the_naming():
    bad = GOOD.replace('assert app.dashboard_is_open(), "ok"', "assert True")
    assert any("always passes" in i for i in validate(bad))
    no_doc = GOOD.replace("Covers: R-1", "")
    assert any("Covers" in i for i in validate(no_doc))
    mismatch = GOOD.replace("tests/test_tc_1_login.py", "tests/test_tc_2_login.py")
    assert any("does not match the test case number" in i for i in validate(mismatch))


def _wrap(body: str, imports: str = "import pytest\n") -> str:
    return (
        "## Autotests\n### tests/test_tc_1_x.py\n```python\n" + imports + "\n\n"
        f'def test_tc_1_x(app):\n    """TC-1: x. Covers: R-1"""\n{body}\n```\n'
    )


@pytest.mark.parametrize(
    "body",
    [
        '    sp = pytest.importorskip("subprocess")\n    assert sp.run(["id"])',
        '    os = pytest.importorskip("os")\n    assert os',
        "    assert ().__class__.__base__.__subclasses__()",
        "    assert vars(__builtins__)['op' + 'en']",
        "    assert type(app)",
        "    assert dir(app)",
        "    setattr(app, 'x', 1)\n    assert app",
        "    breakpoint()\n    assert app",
        "    f = getattr\n    assert f(app, 'x')",
        '    assert (1, "never fails")',
    ],
)
def test_validator_refuses_the_known_bypasses(body):
    assert validate(_wrap(body))


def test_from_import_of_importorskip_is_refused():
    assert validate(_wrap("    assert app", "from pytest import importorskip\nimport pytest\n"))


def test_async_test_functions_are_checked_as_tests():
    async_ok = _wrap("    assert app").replace("def test_tc_1_x", "async def test_tc_1_x")
    assert validate(async_ok) == []
    async_bad = _wrap("    pass").replace("def test_tc_1_x", "async def test_tc_1_x")
    assert any("no assert" in i for i in validate(async_bad))
    async_evil = _wrap('    sp = pytest.importorskip("subprocess")\n    assert sp').replace("def test_tc_1_x", "async def test_tc_1_x")
    assert validate(async_evil)


def test_name_and_doc_dunders_and_normal_code_stay_allowed():
    assert validate(_wrap("    assert app.__doc__ is not None or __name__\n    assert app.type == 'a', 'msg'")) == []


SECOND = GOOD.replace("## Autotests\n", "").replace("tc_1", "tc_2").replace("TC-1", "TC-2").partition("## Missing")[0]


def test_a_file_without_the_folder_goes_next_to_the_others(tmp_path):
    text = GOOD.replace("### tests/", "### ").replace("## Missing", f"{SECOND}## Missing")
    assert validate(text) == [] and list(extract_files(text)) == ["tests/test_tc_1_login.py", "tests/test_tc_2_login.py"]
    assert {p.parent for p in write_files(text, tmp_path)} == {tmp_path / "autotests" / "tests"}


def test_the_same_file_twice_is_sent_back():
    twice = GOOD.replace("## Missing", GOOD.partition("## Missing")[0].replace("## Autotests\n", "").replace("### tests/", "### ") + "## Missing")
    assert any("more than once" in i for i in validate(twice))


@pytest.mark.parametrize("old, new", [
    ("### tests/test_tc_2_login.py\n", "### tests/test_tc_2_login.py\nCovers TC-2, needs a user.\n"),
    ("### tests/test_tc_2_login.py", "### tests/test_tc_2_login.py (TC-2)"),
    ("### tests/test_tc_2_login.py", "### `tests/test_tc_2_login.py`"),
])
def test_a_file_that_cannot_be_read_is_not_lost_silently(old, new):
    text = GOOD.replace("## Missing", f"{SECOND.replace(old, new)}## Missing")
    assert any("test_tc_2_login.py" in i and "right after" in i for i in validate(text))


def test_a_heading_inside_the_code_is_not_a_file():
    assert validate(GOOD.replace("import pytest\n", "import pytest\n### tests/test_other.py\n")) == []
