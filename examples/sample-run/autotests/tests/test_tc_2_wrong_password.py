import pytest


def test_tc_2_wrong_password(app):
    """TC-2: Wrong password shows an error. Covers: R-1"""
    # Step 1: enter a wrong password
    # TODO: app.login('user', 'bad')
    assert app.error_is_shown(), "an error is shown"
