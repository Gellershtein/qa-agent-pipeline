# Telegram bot

`req2test bot [--provider NAME]` serves requirements sent as a message or as a `.md` / `.txt` file and replies with the review, tasks,
test model, autotest review, report and a zip of the generated tests.

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from @BotFather |
| `TELEGRAM_ALLOWED_CHATS` | comma-separated chat ids that may use the bot |

The bot refuses to start with an empty allow-list and silently ignores every other chat. Requirements go through the same masking,
gates and escalation as `req2test run`; the generated tests are sent as files and are not executed.
Stop it with Ctrl+C.
