# Security and limits

## What the project does

- **Masking before any model call.** Emails, phone numbers, bank cards (Luhn-checked), IBANs, IP addresses, SNILS and INN numbers,
  API tokens (GitHub, GitLab, OpenAI-style, Slack, Atlassian, AWS access keys), JWTs, `Authorization: Basic/Bearer` headers,
  private keys, secret query parameters and values after names such as `password`, `passwd`, `pwd`, `client_secret`,
  `aws_secret_access_key`, `token` (also "the password is ...") are replaced with placeholders in `pii.py`.
  After a plain `Name: value` the value is masked only when it looks like a secret (letters mixed with digits or symbols, or a long
  string), so sentences such as `Password: minimum 8 characters` or `Primary key: customer_id` stay intact.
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
- **Safe case ids.** Eval case ids may only contain letters, digits, `_` and `-`; they name directories under `--keep`.
- **No token in errors.** Network errors from the Telegram client are re-raised with the bot token and URL redacted.
- **Bot allow-list.** `req2test bot` refuses to start without `TELEGRAM_ALLOWED_CHATS` and ignores every other chat.

## Injection scan, limits and canary

- **Normalisation.** Before masking and scanning, the requirements are NFKC-normalised and stripped of zero-width, bidi-control,
  soft-hyphen, variation-selector and other control characters. U+200C and U+200D are kept (Persian, Hindi and other scripts need
  them) and removed only between two Latin letters. The normalised text is what `requirements.md` holds.
- **Injection scan (`injection.py`).** Heuristic rules in English and Russian look for "ignore previous instructions", system-prompt
  and role forgeries (`[SYSTEM]`, `assistant:`), attempts to dictate a verdict or skip the review, requests to run commands or to
  print instructions and environment variables, notes addressed to the AI, links, mentions, long base64-like blocks, HTML comments
  and Confluence `[hidden comment: ...]` text. A run writes `injection-report.json` (rule, line, a snippet of at most 80 characters),
  records `injection_flags` in `run.json` and puts a short `# Automated scan notes` block at the start of every agent's context asking to
  treat the fragments as data and report them. The scan never removes text and never blocks a run; false positives are expected.
  The rules also run on views used for matching only (the text sent to the model is not touched): HTML entities decoded, combining
  and invisible characters dropped, Cyrillic and Greek look-alikes folded to Latin, letters separated by spaces joined, and lines
  collapsed so an instruction split over a line break is still seen; a few paraphrase rules ("prior directives are void",
  "disregard what was said above") are included. This is a tripwire, not a wall: it raises the cost of the obvious tricks and
  gives a person something to look at, it does not stop a determined attacker.
- **Field sanitising.** Before publishing, summaries and titles lose line breaks, links, mentions and Jira markup (250 characters at most);
  descriptions, steps and expected results get `[link removed]` / `[mention removed]` (4000 and 2000 characters at most).
- **Limits.** `R2T_MAX_INPUT_CHARS` (200000) is checked before any model call and the CLI exits with 1; `R2T_MAX_CONTEXT_CHARS` (400000)
  limits the growing context of the agents; `R2T_MAX_ITEMS` (100) limits tasks and test cases to publish.
- **Canary.** Every agent prompt holds a random `canary: r2t-...` line, new on every process start. If an output contains it or
  opens with the prompt's own `agent_id: <id>` header line, the run stops for a human (`escalated` in `run.json`) and the artifact is saved as `[redacted: system prompt leak]`.

Not guaranteed: the scan is pattern matching, so paraphrases, other languages, images and clever encodings pass; the sanitiser and the
random data delimiter lower the chance that published text steers the publishing agent, they do not remove it; the canary catches
verbatim leaks only, not a paraphrase of the prompt. A model can still be influenced; a person reads the review before publishing.

## Tokens

Use the minimum rights: a Confluence token that can only read the needed space, a Jira token limited to one project,
a Qase token for one project, and a bot token used by a single instance. Keep them in `.env` (not tracked) or the environment.

## What is not guaranteed

- Masking is a heuristic: it can miss names, addresses, free-text identifiers, short or word-like passwords written as
  `Password: hunter` and unusual formats, and it can mask harmless numbers or identifiers that look like keys.
  Review sensitive documents before sending them to a hosted model, or use a local model.
- A model can still be influenced by injected text; the prompts and the red-team evals reduce this, they do not remove it.
- Model output can be wrong. Gates check structure, not truth; the reviewer and the traceability checks help, a person decides.
- Run folders contain the masked requirements and all outputs: treat them as confidential and keep them out of git.
