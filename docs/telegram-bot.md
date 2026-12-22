# Telegram bot

`req2test bot [--provider NAME]` serves requirements sent as a message or as a `.md` / `.txt` file and replies with the review, tasks,
test model, autotest review, report and a zip of the generated tests.

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from @BotFather |
| `TELEGRAM_ALLOWED_CHATS` | comma-separated chat ids that may use the bot |

The bot refuses to start with an empty allow-list and silently ignores every other chat. Requirements go through the same masking,
gates and escalation as `req2test run`; the generated tests are sent as files and are not executed by the bot.
Stop it with Ctrl+C.

## Safety defaults

- Injection policy is `stop` for the bot (high and critical findings end the run before any agent is called); set `R2T_ON_INJECTION=flag` to only report them.
- Requirements are limited to 200 KB, checked on the reported size and on the downloaded bytes.
- When a run stops, the chat receives the reason and `review.md` if it exists.
- Every result file is masked for personal data and secrets again before it is sent.
- Generated tests are sent as `autotests.zip` and are never executed.
