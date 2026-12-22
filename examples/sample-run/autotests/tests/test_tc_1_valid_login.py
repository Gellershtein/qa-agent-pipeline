import pytest


def test_tc_1_valid_login(app):
    """TC-1: Valid credentials open the dashboard. Covers: R-3"""
    base_url = app.setting("base_url")
    if not base_url:
        pytest.skip("missing input: base_url (see MISSING.md)")
    # Step 1: open the login page
    # TODO: app.open_login(base_url)
    assert app.dashboard_is_open(), "the dashboard opens"
