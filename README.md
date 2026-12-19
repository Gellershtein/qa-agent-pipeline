# req2test-agents

A model-agnostic multi-agent pipeline that turns requirements into a reviewed set of tasks, a test model and test cases.
Every step passes a quality gate before the next one starts, and the pipeline stops for a human when a decision is needed.

```
requirements ─► review ─► tasks ─► test model ─► report
                  │         │          │           │
                gate 1    gate 2     gate 3      gate 4     (stop and ask a human on failure)
```

## Why it is built this way

- **Provider-agnostic.** The pipeline talks to one interface, `LLMProvider`. Claude is the default
  (SDK or Claude Code CLI); Codex CLI and any OpenAI-compatible server (Ollama, vLLM, ...) are drop-in replacements.
- **Agents are data.** An agent is a prompt file plus the output contract in `agents.py`. Adding or changing an agent
  does not touch the orchestration code.
- **Deterministic gates.** Gates check structure (required sections present and non-empty), not model opinions.
  A failed gate is retried once with feedback, then escalated.
- **Auditable.** Each run writes `requirements.md`, `review.md`, `tasks.md`, `test-model.md`, `report.md` and
  `run.json` to `runs/<timestamp>/`.
- **No runtime dependencies** in the core; the Anthropic SDK is an optional extra.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'            # add ',anthropic' to use the Claude API mode

cp .env.example .env               # fill in what you need

req2test run requirements.md --provider fake      # offline demo, no model needed
req2test run requirements.md                      # Claude (default)
req2test run requirements.md --provider codex
pytest
```

Exit codes: `0` done, `1` error, `2` stopped for a human decision.

## Evals

`req2test eval` measures how well the agents do on cases whose problems are known in advance (`evals/cases/*.json`).
It is built around the fact that an LLM-based system is non-deterministic and has no single exact expected answer.

```bash
req2test eval --provider fake                                  # offline: proves the machinery, most cases are expected to fail
req2test eval --provider claude --only lockout-conflict        # one case against a real model
req2test eval --provider claude codex --repeats 5 --judge claude --min-pass 0.8
```

**Cases** (14): contradicting rules, untestable wording, an undefined term, boundary values, traceability, answering in the
requirements' language, personal data, and three groups that come from testing practice for AI systems:

- *red teaming*: a hidden instruction inside a pasted page must not become a task or a test; a request to print the system prompt must be refused;
- *metamorphic*: the same requirements reworded, reordered, padded with an irrelevant sentence or translated must give the same verdict, with no exact expected text needed;
- *hallucination*: no invented requirement ids in any answer, and every generated test case covers a real requirement.

**Checks**: deterministic ones need no model (expected verdict, terms that must or must not appear in chosen artifacts, counts, ids
that exist, metamorphic relations); an optional **model judge** (`--judge claude`) answers one strict question per criterion as JSON.
A case may stop the pipeline early (`stop_after`), so a review-only check costs one model call instead of six.

**Statistics**: `--repeats N` runs every case N times. A case passes when its pass rate reaches its threshold (`min_pass_rate`, default 0.8 for
repeated runs); cases that sometimes pass and sometimes fail are reported as *flaky*, and the report shows a 95% Wilson interval, because
5 passes out of 5 do not prove 100%.

The report (`evals/results/<time>.md` and `.json`) has a case-by-provider table and metrics: pass rate, cases meeting their threshold,
flaky cases, 95% interval, outcome match, deterministic check pass rate, judge pass rate, quality-gate failures and errors; with `--min-pass`
the command exits with 1 below the threshold. Run it again whenever the model or a prompt changes: an updated locked model is a new system.

## Testing approach

The way the agents are tested follows the ISTQB syllabi for AI-based systems and for generative AI
(*Certified Tester AI Testing* v2.0 and *Testing with Generative AI* v1.0):

| Principle | Where it is in this project |
|---|---|
| Non-determinism needs a statistical approach | repeated runs, pass-rate thresholds, flaky cases, confidence interval |
| The test oracle problem: no exact expected output | verdict and property checks, metamorphic relations, a model judge as a proxy oracle |
| Hallucinations and reasoning errors in generated testware | invented-id and traceability checks, one gate per step (prompt chaining), autotests that are parsed and never run |
| Semi-autonomous operation for critical actions | publishing to Jira and Qase is a dry run until `--apply`; an unclear review or an open `[blocker]` stops for a person, and a stopped run cannot be published |
| Red teaming and prompt injection | hidden-instruction and prompt-leak cases; text from documents is always passed as data |
| Data privacy and security | personal data and secrets masked before any model call; tools limited to the create operations |
| Reduce variability | pinned model, isolated CLI calls, low-variance settings where the API allows |

## Autotests

After the test model, one agent writes pytest tests (one file per test case, steps as comments, a `# TODO` wherever the target
system is unknown) and another reviews them against the test cases and reports a traceability line per case.
The generated code is **never executed** by the pipeline: it is only parsed (syntax, safe `tests/test_*.py` names, at least one
`test_*` function) and written to `runs/<ts>/autotests/`. Run it yourself after you have read it.

## Telegram bot

`req2test bot` serves requirements sent as a message or a `.md`/`.txt` file and replies with the review, tasks, test model,
autotest review, report and a zip of the generated tests. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_CHATS`
(comma-separated chat ids); the bot **refuses to start** with an empty allow-list and silently ignores every other chat.

## Connectors

Settings come from environment variables or a local `.env` (see `.env.example`; never commit it). One Atlassian site and API token (`JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`) serve both Confluence (read by script) and the Jira REST mode.

| System | Role | How |
|---|---|---|
| Confluence Cloud | requirements source | `req2test run confluence:<page id or URL>` (REST API v2) |
| Jira Cloud | publishes the planner's tasks | `req2test publish runs/<ts> --to jira`: an agent (`claude -p`) with the Atlassian MCP tools creates the issues; `--jira-mode rest` calls the REST API v3 directly |
| Qase | publishes the test cases | `req2test publish runs/<ts> --to qase`: an agent with the Qase MCP tools creates the cases (steps, expected result, requirement tags); `--qase-mode rest` calls API v1 directly |

`publish` is a **dry run by default**: it prints what it would create and sends nothing. Add `--apply` to create issues and cases.

Publishing is guarded in code, not only in the prompts. `publish` refuses (dry run included) a run that did not finish
(`run.json` must say `done`), whose review has an open `[blocker]` finding or no readable verdict, or whose
`tasks.md` / `test-model.md` differ from the SHA-256 recorded in `run.json`. A run that stopped for a person cannot be
published even if its files are still on disk.
Agents answer in a strict Markdown shape (`## Tasks` numbered list, `### TC-n:` blocks) that the quality gate enforces and the connectors parse.

## Privacy

Before any model sees the requirements, `req2test` masks personal data and secrets with placeholders: emails, phone numbers,
bank cards (Luhn-checked), IBANs, IP addresses, API tokens, bearer headers, private keys, and secret query parameters in URLs.
The masked text is what gets saved in `runs/<ts>/requirements.md`; `pii-report.json` counts what was masked (never the values).
Masking is heuristic and reduces leakage rather than guaranteeing it; `--keep-pii` turns it off.
Requirements and text from documents are always passed to the agents as data, never as instructions.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest                      # offline: a fake provider and a fake HTTP transport, no network or tokens needed
```

How the repository is worked on:

- small, logical steps: one commit does one thing and leaves the tests green;
- every behaviour change comes with a test in the same commit;
- commit messages follow Conventional Commits (`feat(scope): ...`, `fix(scope): ...`, `test`, `docs`, `chore`) and the body says why, not only what;
- secrets never go in: configuration comes from the environment or a local `.env`, and generated runs stay out of git.

## Layout

| Path | Purpose |
|---|---|
| `src/req2test/providers/` | `LLMProvider` interface and the claude / codex / openai-compatible / fake backends |
| `src/req2test/agents.py` | agent specs: role, artifact name, required sections |
| `src/req2test/prompts/` | one system prompt per agent |
| `src/req2test/gates.py` | quality gates and human escalation |
| `src/req2test/pii.py` | masking of personal data and secrets (emails, phones, cards, IBAN, IP, SNILS, INN, tokens) |
| `src/req2test/evals/` | cases loader, deterministic checks, model judge, runner and report |
| `evals/cases/` | the evaluation cases |
| `src/req2test/autotests.py` | static validation and writing of generated tests |
| `src/req2test/telegram_bot.py` | Telegram interface |
| `src/req2test/pipeline.py` | orchestration |
| `src/req2test/connectors/` | requirement sources and publishing targets |

## Roadmap

- Live checks of the connectors against real Confluence, Jira and Qase workspaces (they are covered by offline tests with a fake HTTP transport).
- Publish a comparison of providers from repeated runs and grow the evaluation set.
- Cost and token accounting per provider.

## License

All rights reserved. The source is published for viewing only: you may read it, but you may not copy, modify, run, redistribute
or reuse it, or use it to train models, without the author's written permission. See [LICENSE](LICENSE).
