# Missing inputs

The requirements did not contain the values below, so the generated tests do not invent them. Each dependent
test reads the value through `app.setting("<name>")` and skips itself with a clear reason while it is empty.

## What to provide

| # | Needed | Used by |
|---|--------|---------|
| 1 | base_url of the application under test | TC-1, TC-2 (every test opens the login page) |
| 2 | credentials of an active test user (setting `test_user`) | TC-1 |

## How to provide it

1. Pass a value to `qa-agent-pipeline run-tests` with `--setting name=value`, or in the variable `R2T_SETTING_<NAME>` (better for passwords);
   a test gets it from `app.setting(name)`.
2. Or add the missing facts to the requirements and run the pipeline again.
3. Until then the tests that need a value only skip, and they are not a proof of anything.
