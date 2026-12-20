@@ autotests
## Autotests
### tests/test_tc_1_sign_in.py
```python
import pytest


def test_tc_1_sign_in(app):
    """TC-1: A registered user signs in. Covers: R-1"""
    base_url = app.setting("base_url")
    if not base_url:
        pytest.skip("missing input: base_url (see MISSING.md)")
    # Step 1: open the sign-in page
    # TODO: app.open_sign_in(base_url)
    assert app.account_page_is_open(), "the account page opens"
```

## Missing inputs
- base_url of the application under test - TC-1
- email and password of a registered test user - TC-1
