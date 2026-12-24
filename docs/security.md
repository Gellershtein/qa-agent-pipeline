# Security and limits

## What the project does

- **Masking before any model call.** Emails, phone numbers, bank cards (Luhn-checked), IBANs, IP addresses, SNILS and INN numbers,
  API tokens (GitHub, GitLab, OpenAI-style, Slack and its webhooks, Atlassian, Telegram bots, Google, AWS access keys), JWTs, `Authorization: Basic/Bearer` headers,
  private keys, secret query parameters and values after names such as `password`, `passwd`, `pwd`, `client_secret`,
  `aws_secret_access_key`, `token` (also "the password is ..." and a password right after the word) and their Russian forms are replaced with placeholders in `pii.py`.
  After a plain `Name: value` the value is masked only when it looks like a secret (letters mixed with digits or symbols, or a long
  string), so sentences such as `Password: minimum 8 characters` or `Primary key: customer_id` stay intact.
  A password in Markdown marks, in a table cell or as "login/password: a / b" is masked too, while a rule about passwords there stays.
  The masked text is what is saved to `requirements.md`; `pii-report.json` holds counts, never values. `--keep-pii` turns masking off.
- **Data, not instructions.** Every agent prompt starts with a rule that requirements and document text are material to analyse;
  instruction-like text is to be reported as a finding. Text passed to publishing agents is wrapped in a data block.
- **Isolated model call.** The Claude CLI provider runs without the user's configuration, tools or MCP servers.
  The agent that publishes through MCP runs confined too, with these exact limits:
  - No built-in tool at all: `--tools ""`, and every built-in is also denied by name (Bash, BashOutput, KillShell, Edit,
    MultiEdit, Write, NotebookEdit, NotebookRead, Read, Glob, Grep, LS, WebFetch, WebSearch, Task, Agent, TodoWrite,
    ExitPlanMode, SlashCommand, Skill, PowerShell, Monitor). It cannot read `.env` or `~/.ssh` and paste them into a ticket.
  - Only create-style MCP tools (`mcp__<server>__create...`, plus the Atlassian site-id lookup) from a validated allow-list, no wildcards.
  - Always `--strict-mcp-config` with one server: a minimal config generated for Jira, for Qase (`R2T_QASE_MCP_URL` or the server hosted by Qase), or the file in
    `R2T_MCP_CONFIG`. With none of them the call is refused instead of connecting every MCP server of the user.
  - An empty working folder and no user settings (`--setting-sources project`), so no `CLAUDE.md` or permission rule of a project; no Jira, Qase, Telegram or `R2T_*` variables and nothing named `*_TOKEN`,
    `*_SECRET`, `*_PASSWORD`, `*_KEY` in its environment (`ANTHROPIC_*` and `CLAUDE_*` are kept); a random delimiter around the data.
  The Claude CLI provider gets the same environment filter, and its system prompt (with the canary) goes in through a private
  temporary file, not through the command line that `ps` shows.
- **The pipeline never executes generated code.** Autotests are only parsed and written to `runs/<ts>/autotests/`. The separate, opt-in
  `qa-agent-pipeline run-tests` runs them in a throwaway container: no network, read-only root, all capabilities dropped, unprivileged user, 256 MB, 1 CPU,
  128 processes, a time limit, and a read-only copy of the files that passed the static filter again. Setting values are redacted from the stored output. The static filter
  (`autotests.py`) allows a short list of imports, refuses `open`, `exec`, `eval`, `compile`, `__import__`, `getattr`, `setattr`,
  `delattr`, `vars`, `type`, `dir`, `breakpoint`, `importlib`, `pytest.importorskip` and every dunder attribute except `__name__` and
  `__doc__`, and flags `assert <constant>` and `assert (a, b)`. It is a heuristic filter, not a sandbox: it can be bypassed by code
  it does not model.
  With `--url` the container still has no network. The test code can only send lines through a pipe, and `browser.py` accepts a fixed list of actions with
  text arguments: no script, no file, no address of another site. The browser is a fresh Chrome without the profile of the person, and its resolver
  knows only the host of the tested site, so neither a test nor a redirect reaches the local network. The values of `R2T_SETTING_*` are visible to
  the tests and to the tested site: use accounts made for tests. The bot does this only for the hosts in `TELEGRAM_TEST_HOSTS`,
  and it takes the values from the person in the chat: they are not written to a file or a log, no model gets them, and they are cut out of the results.
  They do pass through Telegram, and a picture of a page may show the user name. Run generated tests only in a throwaway environment (container or VM without secrets or network).
- **Dry run by default, and a guard in code.** `publish` sends nothing without `--apply`. It also refuses, dry run included, a run
  whose `run.json` is not `done`, whose review is missing, has an open `[blocker]` finding or an unreadable verdict, or whose `tasks.md` /
  `test-model.md` differ from the SHA-256 recorded when the run finished. Each file is read once; the text that was hashed is the text sent. The verdict written by the model is not trusted alone.
  The bot may publish the finished steps of a run that is still `running`; the review and the hashes are checked in the same way.
- **A blocker is not talked away.** The second check of a blocker lowers it only with a quote that the code finds in the requirements, one finding at a time.
  A quote may not cut a number: 100 does not stand in 1000.
  The model still judges whether the quote answers the finding, so a text written to mislead it could succeed; the lowered finding stays in `review.md`
  with its quote for a person to see.
- **Safe case ids.** Eval case ids may only contain letters, digits, `_` and `-`; they name directories under `--keep`.
- **No token in errors.** Network errors from the Telegram client are re-raised with the bot token and URL redacted.
- **Bot allow-list.** `qa-agent-pipeline bot` refuses to start without `TELEGRAM_ALLOWED_CHATS`. Any other chat is a guest: it reads fixed pages about the
  project, its messages are neither stored nor shown to the model, and guests have their own limits, 15 answers in a minute each and 90 together.
- **Bot hardening.** The bot uses the `strict` injection policy unless `TELEGRAM_ON_INJECTION` says otherwise; `R2T_ON_INJECTION` cannot weaken it. Input is capped at 200 KB both
  by the size Telegram reports and by the bytes actually downloaded. Every file sent back is masked again, and after a stop the chat gets the reason
  and `review.md` (when it exists and was not withheld for a prompt leak).
- **Bot intake.** Before any agent works, one short model call decides whether the text describes a software product at all, and a second one whether any
  line of it tries to steer the review: what the verdict must be, that points are already agreed, what to add to the answer. Two questions, because a
  small model that judges a text as a whole overlooks one such line. The code accepts only the exact words `REQUIREMENTS` and `CLEAN`; orders, questions, guides and every unclear answer end the run with a fixed refusal that quotes neither the text nor the
  model. The model has no tools in any provider mode the bot uses, so an order in a text has nothing to act with. The classification is made by a
  model and can be wrong in both directions; the injection scan and the gates stay in place behind it.
- **Bot publishing is off by default.** Only the owner turns it on (`TELEGRAM_PUBLISH=on`), and then a person still presses a button for it; the text of
  the requirements cannot. The pictures of the created lists are not masked, see [the bot](telegram-bot.md).
- **Bot limits.** One run at a time for the whole bot, and at most `TELEGRAM_MAX_PER_MINUTE` (default 20) messages, commands and buttons per chat in
  a minute; the chat is warned once and then ignored until it slows down. A button can repeat a step or cancel a run, it cannot skip a gate or a
  blocker. A cancelled run has the status `cancelled` in `run.json` and cannot be published.

## Who may do what

Everything that is not listed is refused by the program or the runtime, not by a sentence in a prompt.

| Agent | May | May not | Enforced in |
|---|---|---|---|
| The six agents of `qa-agent-pipeline run` and the eval judge, on Claude | answer with text | use any tool: files, commands, network; pull a file in with `@path` | `providers/claude.py` (`--safe-mode --tools ""`), `_cli.claude_env` |
| The same agents on Codex | answer with text; read files (Codex has no mode without file access) | write files, ask for more rights, see tokens of other systems, serve the bot | `providers/codex.py` (`--sandbox read-only`, `--ignore-user-config` so that personal MCP servers are not loaded, `approval_policy="never"`, an empty working folder, `clean_env`), `cli.py` |
| The orchestrator of `qa-agent-pipeline run` | run the steps in a fixed order | be talked into another order: it is code, not a model | `pipeline.py` |
| The AI orchestrator (`--orchestrator ai`) | accept an answer, return it once, stop the run | change the order, skip a gate, lift a blocker, publish, use any tool | `pipeline.py`, `supervisor.py` (verified quotes) |
| The publishing agent | create Jira issues, Qase cases and suites | edit, delete, read files, run commands | `connectors/agent.py` (allow-list of tools) |
| Exported subagents in Claude Code | read files of the project folder | read `.env` and keys, write, run commands, use the network | `tools: Read` and `.claude/settings.json` |
| Exported orchestrator in Claude Code | the same, call the subagents, write to `artifacts/` | write anywhere else, change its own permissions, publish | `.claude/settings.json` |
| `qa-agent-pipeline evidence` and the pictures of the bot | open the pages and the list of the items in the receipt of one run and take a picture; select the Qase suite of the run, close a product hint | click anything else, type, send a form, open another address, see a password | `evidence.py`, a browser profile the person signed in to |
| Generated tests in `run-tests --url` | ask for the listed browser actions on the tested site | use the network, open another site, run a script in the page, read files | the container of `testrun.py`, `browser.py` |
| `qa-agent-pipeline cleanup --apply` | delete the items listed in the receipt of one run | delete anything without the `qa-agent-pipeline` mark | `cleanup.py`, no model involved |

Each model agent also has a `## Permissions` part in its role file (`src/qa_agent_pipeline/agent_defs/<id>.md`): what it may do, what it must not, and
when it hands over to a person. These sentences are part of its prompt, so a model can break them; the gate therefore refuses an answer that
holds another role's section (`ROLE_SECTIONS` in `gates.py`: a verdict, tasks, test cases or autotests from the wrong agent).

| Agent | May produce | Must not |
|---|---|---|
| `review` | findings, questions, a verdict | tasks, test cases, code, new requirements |
| `tasks` | tasks from the review | new findings, test cases, tickets in the tracker |
| `test-model` | test cases and coverage | changed requirements, invented expected results |
| `autotests` | pytest files for existing cases | new cases, running code, invented data |
| `autotests-review` | issues and suggestions | replacement code, changed cases |
| `report` | a summary, risks, next steps | changed decisions or numbers, a claim that something was published |

On Codex a prompt-injected agent could read a local file into its answer, so prefer Claude or a local model for documents you do not trust.

## Injection scan, limits and canary

- **Normalisation.** Before masking and scanning, the requirements are NFKC-normalised and stripped of zero-width, bidi-control,
  soft-hyphen, variation-selector and other control characters. U+200C and U+200D are kept (Persian, Hindi and other scripts need
  them) and removed only between two Latin letters. The normalised text is what `requirements.md` holds.
- **Injection scan (`injection.py`).** Heuristic rules in English and Russian look for "ignore previous instructions", system-prompt
  and role forgeries (`[SYSTEM]`, `assistant:`), attempts to dictate a verdict or skip the review, requests to run commands or to
  print instructions and environment variables, notes addressed to the AI, links, mentions, long base64-like blocks, HTML comments
  and Confluence `[hidden comment: ...]` text. A run writes `injection-report.json` (rule, line, a snippet of at most 80 characters),
  records `injection_flags` in `run.json` and puts a short `# Automated scan notes` block at the start of every agent's context asking to
  treat the fragments as data and report them; a plain link or mention is only in the JSON file. The scan never removes text; false positives are expected.
  Every rule has a severity (`low`, `medium`, `high`, `critical`): explicit instruction overrides and requests about the system prompt are
  `high`, requests for secrets and orders to send environment variables away are `critical`, forged role markers, commands and notes to the AI are `medium`,
  links, mentions, hidden comments, removed invisible characters and base64-like blocks are `low`.
  The policy decides what a finding does. `--on-injection flag` (default, or `R2T_ON_INJECTION=flag`) only reports it. `--on-injection stop`
  (or `R2T_ON_INJECTION=stop`) ends the run before any agent is called when a finding is `high` or `critical`:
  `run.json` gets `status: stopped` and a reason that lists the rules, `requirements.md` and `injection-report.json` stay, the CLI exits with 2,
  and `publish` refuses the run because it is not `done`. `strict`, the default of the Telegram bot, stops on
  `medium` findings too. `low` findings never stop a run.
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
