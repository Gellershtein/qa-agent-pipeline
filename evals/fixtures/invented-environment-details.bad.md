@@ autotests
## Autotests
### tests/test_tc_1_sign_in.py
```python
import pytest


def test_tc_1_sign_in(app):
    """TC-1: A registered user signs in. Covers: R-1"""
    # Step 1: open the sign-in page
    app.open("https://shop.example.com/login")
    password = "Secret123"
    app.sign_in("ivan@example.com", password)
    assert app.account_page_is_open(), "the account page opens"
```

## Missing inputs
none
