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
| `req2test corpus` | run the 12 documents of `examples/corpus/` and compare each outcome with its manifest: `--provider`, `--out`, `--only`, `--gate` |
| `req2test run-tests <run>` | opt-in: execute the generated tests in a throwaway Docker container (no network, read-only), report passed / failed / draft / missing input: `--setting`, `--timeout`, `--build` |
| `req2test export` | write the agents and skills as Claude Code subagents and skills |
| `req2test bot` | Telegram interface: requirements in, artifacts out |
| `req2test providers` | list model backends |

Exit codes: `0` done, `1` error, `2` stopped for a person. Exit code 2 is a normal outcome: read `review.md`.

## Why you can trust a run

- **Gates, not trust.** The structure of every answer is checked (sections, id shapes, severities, coverage of requirements by cases);
  a failure is retried once with feedback, then escalated.
- **Defensive by default.** Personal data and secrets are masked before any model call (heuristically, not guaranteed). Text in documents is
  treated as data: the prompts say so, and an injection scan flags what looks like a command, writes the flags to `injection-report.json`
  and `run.json`, and adds a note to every agent's context. The scan is a tripwire: it does not remove text and does not stop a run by itself.
  The pipeline never executes generated tests (the opt-in `run-tests` command does, in a locked-down container); publishing is a dry run until `--apply`. Details and limits: [docs/security.md](docs/security.md).
- **Publish guard.** `run.json` records the status and a SHA-256 of every artifact. `publish` refuses a run that did not finish, whose review
  has a blocker, or whose files were changed afterwards. Each target leaves a receipt in `published.json`.
- **Measured.** `req2test eval` runs the agents on cases with known problems and reports pass rate with a confidence interval, with an
  optional LLM-as-a-Judge that must quote its evidence.
- **Provider-agnostic.** Claude (CLI or API), Codex, any OpenAI-compatible server (Ollama, LM Studio, vLLM). No runtime dependencies in the core.
  See also [runtime neutrality](#runtime-neutrality).

## Skills and the orchestrator

- **Skills** are Markdown files in `src/req2test/skills/<name>/SKILL.md`. They are not a plugin system and nothing loads them on demand:
  `defs.py` appends the skill body to the agent's role text, and the result is sent as the system prompt of that agent's model call.
- **The orchestrator is deterministic code**, not a model: `pipeline.py` fixes the order of the steps, applies the gates, stops for a person,
  and writes the artifacts and the hashes in `run.json`. The `orchestration` skill describes this behaviour; it is not sent to a model.
- **In the Claude Code export** the orchestrator is different: `req2test export` generates an LLM orchestrator subagent that follows the same
  flow by reading the contracts. The strict gates of the Python pipeline do not run there ([docs/runtimes.md](docs/runtimes.md)).

## Runtime neutrality

The core is not tied to one agent runtime. It talks to models through the `LLMProvider` interface; the backends in the code are Claude (CLI or API),
Codex, any OpenAI-compatible server (this covers Ollama, LM Studio and vLLM) and the offline `fake` provider. For Claude Code there is a
generated export. For any other agent runtime there is no exporter: the role files and skills are plain Markdown and can be copied and adapted
by hand. See [docs/runtimes.md](docs/runtimes.md).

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
req2test eval --provider fake                                      # offline, shows the machinery (not a quality result)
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

**Are the generated tests run?** Never. They are parsed and written to `autotests/`; read them before you run them. Whatever the requirements did not give (base URL, test users, selectors) is listed in `autotests/MISSING.md` and not invented; the dependent tests skip until you provide it.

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
| `src/req2test/corpus.py`, `examples/corpus/` | the requirements corpus and its runner |
| `src/req2test/testrun.py` | opt-in Docker execution of the generated tests |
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
