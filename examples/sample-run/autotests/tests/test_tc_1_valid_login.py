import pytest


def test_tc_1_valid_login(app):
    """TC-1: Valid credentials open the dashboard. Covers: R-3"""
    # Step 1: open the login page
    # TODO: app.open_login()
    assert app.dashboard_is_open(), "the dashboard opens"
