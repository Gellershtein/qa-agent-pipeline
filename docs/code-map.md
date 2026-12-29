# Code map

Who does what. Read this first when you open the source; each module also starts with a docstring that says the same in more detail.
Environment variables of the program start with `R2T_` (requirements to tests); those of an external system carry its name (`JIRA_`, `QASE_`, `TELEGRAM_`).

## The flow and its owners

```
requirements (file, Confluence or Telegram)
   │  cli.py, connectors/confluence.py, telegram_bot.py   read the source
   ▼
pii.py            mask personal data and secrets          (before any model call)
injection.py      normalise, scan for injection, limits    (before any model call)
   ▼
pipeline.py       orchestrator: runs the agents in order, owns run.json and the run folder
   │  agents.py + defs.py + skills/ + agent_defs/    what each agent is and how its prompt is built
   │  providers/                                      the model call (Claude, Codex, OpenAI-compatible, fake)
   │  intake.py                                       Telegram only: is the text requirements at all
   │  gates.py + contracts.py + md.py + autotests.py  deterministic checks of every answer
   │  supervisor.py                                   optional AI orchestrator: checks the meaning of every answer
   ▼
review → tasks → test model → autotests → autotests review → report
   ▼
publish.py        guard (status, blocker, hashes), order Jira → Qase, receipt published.json
evidence.py       screenshots of what the receipt lists (`qa-agent-pipeline evidence`)
cleanup.py        deletes what the receipt lists (`qa-agent-pipeline cleanup`)
   │  connectors/jira*.py, connectors/qase*.py, connectors/agent.py
   ▼
Jira tasks, Qase cases
```

## Modules

| Module | Role | Called by |
|---|---|---|
| `cli.py` | the `qa-agent-pipeline` command: `run`, `publish`, `eval`, `corpus`, `run-tests`, `evidence`, `cleanup`, `export`, `bot`, `doctor`, `init`, `providers`; maps errors to exit codes 0 / 1 / 2 | the user |
| `pipeline.py` | the orchestrator: masking, scan, the agents in order, gates, escalation, artifacts, `run.json` | `cli.py`, `telegram_bot.py`, `evals/runner.py` |
| `agents.py` | the list of agents (`AgentSpec`): id, artifact, required sections, formats, validator; builds each system prompt | `pipeline.py` |
| `defs.py` | reads `agent_defs/*.md` and `skills/*/SKILL.md` and composes the prompt | `agents.py`, `export.py` |
| `contracts.py` | validators of every agent's output: ids `R-n` `F-n` `Q-n` `TC-n`, severities, coverage, verdict rule | `agents.py`, `gates.py` |
| `gates.py` | runs the checks after an agent, retries once with feedback, then escalates to a person; decides whether the review blocks | `pipeline.py` |
| `md.py` | tiny Markdown section parser used by the validators (ignores fenced code, flags duplicate headings) | `contracts.py`, `gates.py` |
| `blockers.py` | asks about each `[blocker]` of a review whether the requirements already answer it; lowers it only with a verified quote | `pipeline.py` |
| `autotests.py` | extracts generated pytest files and checks them statically (allowed imports, denied names, dunder access); never runs them | `agents.py` |
| `supervisor.py` | the AI orchestrator (`--orchestrator ai`): accepts an answer, returns it once or stops the run; a remark needs a verified quote | `pipeline.py` |
| `counts.py` | counts findings, tasks, cases and issues in the artifacts for the report, so no number depends on a model | `pipeline.py` |
| `pii.py` | masks personal data and secrets; heuristic, reports counts only | `pipeline.py` |
| `injection.py` | Unicode normalisation, injection tripwire, size limits, system-prompt canary and leak check | `pipeline.py`, `agents.py` |
| `browser.py` | the browser of `run-tests --url`: a fixed list of actions, one host, an empty session and a picture per test | `testrun.py`, `autotests.py` (names of the actions) |
| `testrun.py` | optional: runs the generated tests in a throwaway Docker container (no network, read-only, limits) and writes `test-run.md` / `test-run.json`; see [getting-started.md](getting-started.md) | `cli.py` |
| `corpus.py` | runs `examples/corpus/` through the pipeline and compares each run with `manifest.json`; see [corpus.md](corpus.md) | `cli.py` |
| `publish.py` | publish guard, Jira then Qase, dry run by default, receipt with history | `cli.py`, `telegram_bot.py` |
| `evidence.py` | screenshots of the published items through a signed-in Chrome profile; one picture of each list and one per item | `cli.py`, `telegram_bot.py` |
| `cleanup.py` | deletes the items that `published.json` says the run created; lists only without `--apply` | `cli.py` |
| `export.py` | writes the agents and skills as Claude Code subagents and skills | `cli.py` |
| `doctor.py` | `doctor` and `init`: environment check and `.env` creation | `cli.py` |
| `config.py` | settings from the environment and a local `.env` | `providers/`, `cli.py` |
| `intake.py` | two one-word model checks: the text is requirements, and no line of it steers the review; anything else is refused | `pipeline.py` (for the bot) |
| `telegram_bot.py` | long-polling Telegram bot: allow-list, guests, command menu, buttons, the start and the end of a run | `cli.py` |
| `bot_settings.py` | the `TELEGRAM_*` variables, checked at the start, and the rate limit | `telegram_bot.py` |
| `bot_session.py` | the state of one document in one chat, captions of the steps, the section with the answers | `bot_control.py`, `bot_results.py`, `telegram_bot.py` |
| `bot_control.py` | the `RunControl` of a chat: questions between the steps, answers to the review, repeat and cancel | `telegram_bot.py` |
| `bot_chat.py` | what is sent: messages, buttons, keyboard, files, the progress message | `bot_results.py`, `telegram_bot.py` |
| `bot_results.py` | the results of a run: files, Jira and Qase, pictures, tests in a browser | `telegram_bot.py` |
| `bot_texts.py` | every text of the bot in Russian and English, translated headings for the files in the chat | `telegram_bot.py` |
| `bot_about.py` | the pages about the project for the chat, from `about/<language>/*.md` | `telegram_bot.py` |
| `telegram_api.py` | the Bot API client: JSON calls, file download and upload, no token in errors | `telegram_bot.py` |

### `providers/`

`base.py` defines `LLMProvider` and `ProviderError`. `claude.py` (CLI or API), `codex.py`, `openai_compat.py` and `fake.py` implement it;
`_cli.py` runs a model CLI with a clean environment and the prompt on stdin. Nothing outside this package knows how a model is called.

### `connectors/`

| Module | Role |
|---|---|
| `base.py` | the interfaces `RequirementsSource`, `TaskTracker`, `TestManagement` and the plain `FileSource` |
| `errors.py` | `ApiError`, `ConfigError`, `PartialFailure` (what was already created) |
| `http.py` | JSON client with timeouts, retries, redaction of secrets in errors, no redirects, https only |
| `confluence.py` | read a page by id or URL and turn it into plain requirements text |
| `parse.py` | turn `tasks.md` and `test-model.md` into task and case items |
| `jira.py`, `qase.py` | REST writers (dedupe, partial failure, suite per run) |
| `jira_mcp.py`, `qase_mcp.py`, `agent.py` | writers that run a confined agent with only create tools, and parse its answer |

### `evals/`

How a case becomes a verdict: `model.py` loads the case → `runner.py` runs the pipeline on it → `checks.py` runs deterministic checks →
`judge.py` asks a model judge for evidence-backed verdicts → `gate.py` applies the quality gate → `report.py` writes Markdown and JSON.
`fixtures.py` runs the deterministic checks on stored good and bad answers so the checks themselves are tested.

## Data that is not code

| Folder | What |
|---|---|
| `src/qa_agent_pipeline/skills/<name>/SKILL.md` | the task of an agent: when to use it, input, algorithm, output contract, limits, injection defence, done criteria |
| `src/qa_agent_pipeline/agent_defs/<id>.md` | the role of an agent, its permissions and the skill it uses |
| `evals/cases/*.json` | the golden dataset: input, expected and forbidden behaviour, checks |
| `evals/fixtures/` | a good and a bad answer for the cases that need proof that their checks work |
| `examples/` | sample requirements and a sample run |

## Where to change what

| I want to … | Change |
|---|---|
| change what an agent does | its `skills/<name>/SKILL.md` and, if the format changes, `contracts.py` and `agents.py` (a test keeps them in step) |
| add an agent | `agent_defs/`, `skills/`, `agents.py` (the order is the order of the list), its question in `supervisor.py`, its texts in `bot_texts.py`, the steps in `evals/runner.py`, the orchestration skill |
| support another model backend | a new class in `providers/`, register it in `providers/__init__.py` |
| add an issue tracker or a test-management system | a writer in `connectors/`, wire it in `publish.py` |
| add an eval case | `evals/cases/<id>.json`, and a good and a bad fixture if it is critical or blocking |
