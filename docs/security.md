# Security and limits

## What the project does

- **Masking before any model call.** Emails, phone numbers, bank cards (Luhn-checked), IBANs, IP addresses, SNILS and INN numbers,
  API tokens, bearer headers, private keys and secret query parameters are replaced with placeholders in `pii.py`.
  The masked text is what is saved to `requirements.md`; `pii-report.json` holds counts, never values. `--keep-pii` turns masking off.
- **Data, not instructions.** Every agent prompt starts with a rule that requirements and document text are material to analyse;
  instruction-like text is to be reported as a finding. Text passed to publishing agents is wrapped in a data block.
- **Isolated model call.** The Claude CLI provider runs without the user's configuration, tools or MCP servers.
  The agent that publishes through MCP runs confined too: only create-style tools (a validated allow-list, no wildcards),
  no shell, file or web tools, no user settings, a single MCP server from a temporary minimal config (or `R2T_MCP_CONFIG`),
  no Jira, Qase or Telegram credentials in its environment, and a random delimiter around the data it copies.
- **Generated code is never executed.** Autotests are only parsed (syntax, safe `tests/test_*.py` names, at least one `test_*` function)
  and written to `runs/<ts>/autotests/`.
- **Dry run by default, and a guard in code.** `publish` sends nothing without `--apply`. It also refuses, dry run included, a run
  whose `run.json` is not `done`, whose review has an open `[blocker]` finding or an unreadable verdict, or whose `tasks.md` /
  `test-model.md` differ from the SHA-256 recorded when the run finished. The verdict written by the model is not trusted alone.
- **Bot allow-list.** `req2test bot` refuses to start without `TELEGRAM_ALLOWED_CHATS` and ignores every other chat.

## Tokens

Use the minimum rights: a Confluence token that can only read the needed space, a Jira token limited to one project,
a Qase token for one project, and a bot token used by a single instance. Keep them in `.env` (not tracked) or the environment.

## What is not guaranteed

- Masking is a heuristic: it can miss names, addresses, free-text identifiers and unusual formats, and it can mask harmless numbers.
  Review sensitive documents before sending them to a hosted model, or use a local model.
- A model can still be influenced by injected text; the prompts and the red-team evals reduce this, they do not remove it.
- Model output can be wrong. Gates check structure, not truth; the reviewer and the traceability checks help, a person decides.
- Run folders contain the masked requirements and all outputs: treat them as confidential and keep them out of git.
