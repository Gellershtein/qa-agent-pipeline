# Missing inputs

The requirements did not contain the values below, so the generated tests do not invent them. Each dependent
test reads the value through `app.setting("<name>")` and skips itself with a clear reason while it is empty.

## What to provide

| # | Needed | Used by |
|---|--------|---------|
| 1 | base_url of the application under test | TC-1, TC-2 (every test opens the login page) |
| 2 | credentials of an active test user (setting `test_user`) | TC-1 |

## How to provide it

1. Add the values to the configuration behind the `app` fixture in your own `conftest.py`
   (for example from environment variables) and return them from `app.setting(name)`.
2. Or add the missing facts to the requirements and run the pipeline again.
3. Run the tests in a throwaway environment. Until then they only skip, and they are not a proof of anything.
