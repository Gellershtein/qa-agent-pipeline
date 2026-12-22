# Telegram bot

`req2test bot [--provider NAME]` takes requirements in a chat, runs the pipeline and sends the files of every step back.
The texts of the bot are in Russian; the artifacts follow the language of the requirements.

## Setup

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from @BotFather |
| `TELEGRAM_ALLOWED_CHATS` | comma-separated chat ids that may use the bot |
| `TELEGRAM_MAX_PER_MINUTE` | messages, commands and buttons served per chat in a minute, 20 by default |

At the start the bot checks the token and publishes its command menu. Stop it with Ctrl+C; a run that is under way ends with it.

To keep everything on your own computer, run the bot on a local model ([providers](providers.md)):

```bash
R2T_OPENAI_MODEL=<local model name> req2test bot --provider openai-compatible
```

## In the chat

1. Send the requirements as a message or as a `.md` / `.txt` file, or take the example from `/example`. Several messages, for example a file, a
   comment and the address of the site, are joined into one document until the run starts. The bot does not open the site; its address goes into
   the test cases and autotests.
2. Choose how to run them: all at once or step by step.
3. One message shows the state of every step. The file of a step arrives as soon as the step is done.
4. In the step-by-step mode the bot waits after each step: go on, run the rest without stops, repeat the step or cancel.
5. When a step fails, a button repeats it. After a blocker the bot sends `review.md`, lists the blockers and open questions and asks for corrected
   requirements; another button closes the run.

| Command | What it does |
|---|---|
| `/start`, `/help` | explains the bot |
| `/example` | sends sample requirements that can be run at once |
| `/status` | shows the state of the run |
| `/cancel` | ends the run; a model call that is under way finishes first |

The bot serves one run at a time. While it runs, new requirements are refused, not queued. A run that waits an hour for a button is cancelled.
Documents that have not started yet are kept in memory only and are gone after a restart.

## Safety defaults

- The bot refuses to start with an empty allow-list and silently ignores every other chat.
- Requirements go through the same masking, gates and stops as in `req2test run`. No button skips a gate or a blocker.
- Only requirements are accepted. An intake check refuses orders, questions, guides and other texts before any agent works, and
  requirements with a line that tries to steer the review.
- Injection policy is `strict` for the bot: findings of medium severity and above end the run before any model call. `TELEGRAM_ON_INJECTION`
  sets `stop` or `flag` instead; `R2T_ON_INJECTION` is for the command line and does not change the bot.
- Requirements are limited to 200 KB, checked on the reported size and on the downloaded bytes.
- Every text file is masked for personal data and secrets again before it is sent.
- Generated tests are sent as `autotests.zip` and are never executed.
- The bot does not publish anything to Jira or Qase.
