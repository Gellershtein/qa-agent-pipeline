## Autotests
### tests/test_tc_1_valid_login.py
```python
import pytest


def test_tc_1_valid_login(app):
    """TC-1: Valid credentials open the dashboard. Covers: R-3"""
    # Step 1: open the login page
    # TODO: app.open_login()
    assert app.dashboard_is_open(), "the dashboard opens"
```

### tests/test_tc_2_wrong_password.py
```python
import pytest


def test_tc_2_wrong_password(app):
    """TC-2: Wrong password shows an error. Covers: R-1"""
    # Step 1: enter a wrong password
    # TODO: app.login('user', 'bad')
    assert app.error_is_shown(), "an error is shown"
```

