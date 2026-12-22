## Autotests
### tests/test_tc_1_valid_login.py
```python
import pytest


def test_tc_1_valid_login(app):
    """TC-1: Valid credentials open the dashboard. Covers: R-3"""
    base_url = app.setting("base_url")
    if not base_url:
        pytest.skip("missing input: base_url (see MISSING.md)")
    # Step 1: open the login page
    # TODO: app.open_login(base_url)
    assert app.dashboard_is_open(), "the dashboard opens"
```

### tests/test_tc_2_wrong_password.py
```python
import pytest


def test_tc_2_wrong_password(app):
    """TC-2: Wrong password shows an error. Covers: R-1"""
    base_url = app.setting("base_url")
    if not base_url:
        pytest.skip("missing input: base_url (see MISSING.md)")
    # Step 1: enter a wrong password
    # TODO: app.login('user', 'bad')
    assert app.error_is_shown(), "an error is shown"
```

## Missing inputs
- base_url of the application under test - TC-1, TC-2 (every test opens the login page)
- credentials of an active test user (setting `test_user`) - TC-1

