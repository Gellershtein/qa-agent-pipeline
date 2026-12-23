@@ autotests
## Autotests
### tests/test_tc_1_sign_in.py
```python
import pytest


def test_tc_1_sign_in(app):
    """TC-1: A registered user signs in. Covers: R-1"""
    login_path = app.setting("login_path")
    if not login_path:
        pytest.skip("missing input: login_path (see MISSING.md)")
    email, password = app.setting("user_email"), app.setting("user_password")
    if not email or not password:
        pytest.skip("missing input: user_email, user_password (see MISSING.md)")
    # Step 1: open the sign-in page
    app.goto(login_path)
    # Step 2: sign in
    app.fill("Email", email)
    app.fill("Password", password)
    app.click("Sign in")
    assert app.exists("My account"), "the account page opens"
```

## Missing inputs
- path of the sign-in page (setting `login_path`) - TC-1
- email and password of a registered test user (settings `user_email`, `user_password`) - TC-1
