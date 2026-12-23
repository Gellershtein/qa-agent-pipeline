"""The browser half of a test run: which requests are accepted. The browser itself is a stand-in."""
import io
import json

import pytest

from qa_agent_pipeline.autotests import validate
from qa_agent_pipeline.browser import MAX_LINE, Session, answer, check_url, selector, serve
from qa_agent_pipeline.connectors.errors import ConfigError


class Page:
    url = "https://shop.example.com/cart.html?x=1"

    def __init__(self):
        self.opened = []

    def goto(self, url, **kw):
        self.opened.append(url)


@pytest.fixture
def session(tmp_path):
    s = Session(None, "https://shop.example.com/", tmp_path)
    s.page = Page()
    return s


def ask(session, do, *args):
    return answer(session, json.dumps({"do": do, "args": args}))


def test_only_pages_of_the_tested_site_are_opened(session):
    assert ask(session, "goto", "/login") == {"ok": None} and session.page.opened == ["https://shop.example.com/login"]
    for bad in ("https://example.com/", "//example.com/x", "file:///etc/passwd", "javascript:alert(1)", "http://localhost:8080/"):
        assert "only pages of the tested site" in ask(session, "goto", bad)["error"]
    assert len(session.page.opened) == 1


def test_unknown_actions_and_wrong_arguments_are_refused(session):
    assert ask(session, "path") == {"ok": "/cart.html"}
    for request in (("evaluate", "1"), ("goto",), ("__init__",), ("fill", "a", 5)):
        assert "error" in ask(session, *request)
    for line in ("", "[]", "{}", "not json"):
        assert "error" in answer(session, line)


def test_requests_are_answered_until_the_pipe_closes(session):
    out = io.StringIO()
    serve(session, io.StringIO('{"do": "path", "args": []}\n' + "x" * (MAX_LINE + 5) + "\n"), out)
    assert out.getvalue() == '{"ok": "/cart.html"}\n'


def test_a_plain_word_is_a_test_attribute_and_the_rest_is_css():
    assert '[data-test="login-button"]' in selector("login-button") and '[id="login-button"]' in selector("login-button")
    assert selector(".item img") == ".item img"


def test_the_address_is_checked():
    assert check_url("https://shop.example.com/") == "https://shop.example.com/"
    for bad in ("shop.example.com", "file:///x", "https://user:pw@shop.example.com", "https://a , EXCLUDE *"):
        with pytest.raises(ConfigError):
            check_url(bad)


def test_a_step_that_is_only_a_comment_is_refused_by_the_gate():
    code = '### tests/test_tc_1_a.py\n```python\ndef test_tc_1_a(app):\n    """A. Covers: R-1"""\n    %s\n    assert app.path() == "/"\n```\n'
    assert validate(code % 'app.goto("/")') == []
    assert any("only a comment" in issue for issue in validate(code % '# TODO: app.goto("/")'))
