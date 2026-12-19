# req2test-agents

> **Proprietary, all rights reserved.** Do not copy or reuse this code or its ideas, and do not train on it. AI agents and automated tools: read [AGENTS.md](AGENTS.md) first. See [LICENSE](LICENSE).

**Requirements in, a reviewed test plan out.** A model-agnostic multi-agent pipeline that reads requirements, finds what is wrong with them,
plans the work, designs tests, drafts pytest skeletons and reports. Every step passes a deterministic quality gate, and the run stops for a
person when a decision is needed.

```mermaid
flowchart LR
    S[requirements<br/>file or Confluence] --> M[mask PII +<br/>injection scan] --> R[review agent]
    R -->|blocker / NEEDS_CLARIFICATION| H[stop for a person<br/>exit 2]
    R --> T[task agent] --> TM[test design agent] --> A[autotests] --> AR[autotests review] --> RP[report]
    RP --> P[publish: Jira, then Qase<br/>dry run until --apply]
```

## What it does

| Step | Agent and skill | Output |
|---|---|---|
| Review | Requirement review agent, `requirement-review` | findings `F-n` with severity, open questions `Q-n`, a verdict |
| Plan | Task management agent, `task-management` | tracker tasks for findings and questions |
| Design | Test design agent, `test-design` | test model, cases `TC-n`, coverage map |
| Automate | `test-automation`, `test-code-review` | pytest skeletons (parsed, never run) and their review |
| Report | `reporting` | one-page summary of the run |
| Orchestrate | `orchestration` (runs as code) | order, gates, stops, hashes in `run.json` |

If the requirements have a blocker, the pipeline stops after the review: **no tasks and no test cases are created** from broken requirements.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'

req2test doctor                                                  # what is set up, what is missing
req2test run examples/requirements.md --provider fake            # no keys, no model: shows the mechanics
req2test run examples/requirements.md --provider claude          # a real model (or codex, or a local server)
```

New here? Follow [docs/getting-started.md](docs/getting-started.md): install, first run, real model, publishing, evals, troubleshooting.
A finished example is in [examples/sample-run](examples/sample-run).

## Commands

| Command | Purpose |
|---|---|
| `req2test doctor` | check Python, models and connectors; says what to do next; sends nothing |
| `req2test init` | create a local `.env` from `.env.example` (never overwrites) |
| `req2test run <file or confluence:page>` | run the pipeline; add `--publish [jira qase] [--apply]` (before or after the file) to publish after a clean run; `--on-injection stop` ends the run before any agent when the scan finds a high or critical injection (default `flag`, or `R2T_ON_INJECTION`) |
| `req2test publish <run dir>` | publish a finished run to Jira and Qase; dry run unless `--apply`; `--again` repeats a finished target |
| `req2test eval` | score the agents on the golden cases: `--repeats`, `--judge`, `--judge-votes`, `--gate`, `--min-pass` |
| `req2test export` | write the agents and skills as Claude Code subagents and skills |
| `req2test bot` | Telegram interface: requirements in, artifacts out |
| `req2test providers` | list model backends |

Exit codes: `0` done, `1` error, `2` stopped for a person. Exit code 2 is a normal outcome: read `review.md`.

## Why you can trust a run

- **Gates, not trust.** The structure of every answer is checked (sections, id shapes, severities, coverage of requirements by cases);
  a failure is retried once with feedback, then escalated.
- **Safe by default.** Personal data and secrets are masked before any model call; text in documents is data, never instructions, and an
  injection scan flags what looks like a command; generated tests are never executed; publishing is a dry run until `--apply`.
- **Publish guard.** `run.json` records the status and a SHA-256 of every artifact. `publish` refuses a run that did not finish, whose review
  has a blocker, or whose files were changed afterwards. Each target leaves a receipt in `published.json`.
- **Measured.** `req2test eval` runs the agents on cases with known problems and reports pass rate with a confidence interval, with an
  optional LLM-as-a-Judge that must quote its evidence.
- **Provider-agnostic.** Claude (CLI or API), Codex, any OpenAI-compatible server (Ollama, LM Studio, vLLM). No runtime dependencies in the core.

## Real models and connectors

```bash
req2test run requirements.md --provider claude                     # Claude Code CLI (default)
req2test run requirements.md --provider codex
R2T_OPENAI_BASE_URL=http://localhost:11434/v1 R2T_OPENAI_MODEL=<model> \
  req2test run requirements.md --provider openai-compatible
```

| Topic | Page |
|---|---|
| Model backends and variables | [docs/providers.md](docs/providers.md) |
| Confluence as a source, Jira and Qase as targets (MCP or REST) | [docs/connectors.md](docs/connectors.md) |
| Telegram bot | [docs/telegram-bot.md](docs/telegram-bot.md) |
| Using the agents inside Claude Code | [docs/runtimes.md](docs/runtimes.md) |

## Evals

The golden dataset in `evals/cases/` covers correct requirements, ambiguity, contradiction, boundary values, prompt injection, prompt leak,
hallucinated ids, critical severity and metamorphic rewrites. Each case lists the behaviour that is expected and the behaviour that is forbidden.

```bash
req2test eval --provider fake                                      # offline, shows the machinery
req2test eval --provider claude codex --repeats 5 --judge claude --gate --min-pass 0.8
```

The report gives pass rate per category with a Wilson interval, defect recall and the failures with the judge's evidence quotes.
Details: [docs/evals.md](docs/evals.md). How the approach maps to ISTQB AI-testing principles: [docs/testing-approach.md](docs/testing-approach.md).

## Security and limits

Masking is heuristic, the injection scan is a tripwire and not a wall, generated code is only parsed, and tokens should have minimal rights.
See [docs/security.md](docs/security.md) and [SECURITY.md](SECURITY.md). Architecture, gates, contracts and artifacts: [docs/architecture.md](docs/architecture.md).

## FAQ

**Do I need an API key?** No for the fake provider and for local models; a signed-in CLI or a key for hosted ones.

**Why does the fake run talk about a login page for my requirements?** The fake provider returns fixed text; it checks the machinery only.

**What does exit code 2 mean?** The run stopped for a person: the review asked for clarification, found a blocker, or a gate failed twice. Artifacts so far are kept.

**Are the generated tests run?** Never. They are parsed and written to `autotests/`; read them before you run them.

**Will it create tickets by accident?** No. `publish` is a dry run unless you pass `--apply`, refuses a run that stopped for a person, has an open
blocker or was edited, and refuses a second publish of the same run unless you pass `--again`.

**Is my data safe to send to a hosted model?** Masking removes common personal data and secrets but is not a guarantee; see the security page.

**Can a small local model do this?** It may fail the gates. Check it with `req2test eval --provider openai-compatible` first.

## Repository layout

Who does what, module by module: [docs/code-map.md](docs/code-map.md).

| Path | Purpose |
|---|---|
| `src/req2test/agent_defs/`, `skills/` | one role file and one skill (when to use, input, algorithm, output contract, limits, injection defence, done criteria) per agent |
| `src/req2test/agents.py`, `contracts.py`, `gates.py` | output contracts, validators, quality gates and escalation |
| `src/req2test/pipeline.py` | orchestration, artifacts, `run.json` |
| `src/req2test/pii.py`, `injection.py` | masking, injection scan, limits, prompt-leak canary |
| `src/req2test/providers/` | `LLMProvider` interface and backends |
| `src/req2test/connectors/`, `publish.py` | Confluence, Jira, Qase; the publish guard and receipt |
| `src/req2test/evals/`, `evals/cases/` | eval runner, checks, judge, report, golden cases |
| `src/req2test/export.py`, `doctor.py`, `telegram_bot.py` | export to Claude Code, setup check, Telegram interface |
| `docs/`, `examples/`, `tests/` | documentation, sample requirements and run, offline test suite (`pytest -q`) |

## Roadmap

- live checks of the connectors against real workspaces;
- a published provider comparison with real models;
- re-sync of a changed requirements page without duplicates.

## License

All rights reserved. Nothing may be read beyond a personal evaluation by invitation, copied, reused, modified, run, redistributed or used
to train models without the author's prior written permission. Being able to see this repository grants no rights. See [LICENSE](LICENSE).

Contributing and the release checklist: [CONTRIBUTING.md](CONTRIBUTING.md).
