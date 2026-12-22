# req2test-agents

A model-agnostic multi-agent pipeline that turns requirements into a review, tasks, a test model, pytest skeletons and a report.
Every step passes a deterministic quality gate, and the run stops for a human when a decision is needed.

```mermaid
flowchart LR
    S[requirements] --> M[mask PII] --> R[review] --> T[tasks] --> TM[test model] --> A[autotests] --> AR[autotests review] --> RP[report]
    R -. gate fails twice / NEEDS_CLARIFICATION .-> H[human, exit 2]
    RP --> P[publish to Jira / Qase: dry run, then --apply]
```

## Why

- **Provider-agnostic**: Claude (CLI or API), Codex, any OpenAI-compatible server (Ollama, LM Studio, vLLM) behind one interface.
- **Gates, not trust**: structure is checked after every agent; a failure is retried once with feedback, then escalated.
- **Safe by default**: personal data is masked before any model call, generated tests are never executed, publishing is a dry run until `--apply`.
- **Measured**: `req2test eval` scores the agents on cases with known problems, with repeated runs and confidence intervals.
- **No runtime dependencies** in the core.

## Quick start (5 minutes, no keys)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'

req2test run examples/requirements.md --provider fake --out /tmp/r2t-demo
ls /tmp/r2t-demo/*/                                   # review.md tasks.md test-model.md report.md ...
JIRA_PROJECT=PROJ QASE_PROJECT=DEMO req2test publish /tmp/r2t-demo/*/   # dry run: lists what would be created
pytest -q
```

The fake provider returns canned answers: it demonstrates the mechanics, not model quality.
A ready result is in [examples/sample-run](examples/sample-run).

## How to check it works

| Command | Expected result | Exit code |
|---|---|---|
| `req2test run examples/requirements.md --provider fake --out /tmp/r2t-demo` | `Done. Artifacts in /tmp/r2t-demo/<timestamp>` | 0 |
| `JIRA_PROJECT=PROJ QASE_PROJECT=DEMO req2test publish <run dir>` | a `(dry-run)` list for jira and qase, `Dry run: nothing was sent.` | 0 |
| `req2test providers` | `claude`, `codex`, `openai-compatible`, `fake` | 0 |
| `req2test run missing.md --provider fake` | `error: ...` on stderr | 1 |
| `req2test eval --provider fake --out /tmp/r2t-eval` | a report with a table and a `Failures` list, saved as `.md` and `.json` | 0 (1 with `--min-pass` above the pass rate) |
| `pytest -q` | all tests pass, offline | 0 |

Exit code 2 means a run stopped for a human decision (review verdict `NEEDS_CLARIFICATION` or a gate that failed twice).

## Real models

```bash
req2test run requirements.md --provider claude                     # Claude Code CLI (default)
req2test run requirements.md --provider codex
R2T_OPENAI_BASE_URL=http://localhost:11434/v1 R2T_OPENAI_MODEL=<model> \
  req2test run requirements.md --provider openai-compatible        # Ollama, LM Studio, vLLM
```

Variables and details: [docs/providers.md](docs/providers.md). Connectors (Confluence as a source, Jira and Qase as targets):
[docs/connectors.md](docs/connectors.md). Telegram interface: [docs/telegram-bot.md](docs/telegram-bot.md).

## Evals

`req2test eval` runs the agents on cases whose problems are known in advance (contradictions, untestable wording, undefined terms,
boundary values, prompt injection, prompt leak, hallucinated ids, metamorphic rewrites) with deterministic checks, an optional model judge,
`--repeats N` and a Wilson interval. The judge answers with a verbatim quote for every expected property and checks the forbidden
behaviour; `--judge-votes` takes a majority and `--gate` applies the suite rules (critical cases, per-category pass rate, defect recall).

```bash
req2test eval --provider fake                                      # offline, shows the machinery
req2test eval --provider claude codex --repeats 5 --judge claude --min-pass 0.8
```

Details: [docs/evals.md](docs/evals.md). How the testing approach maps to ISTQB principles: [docs/testing-approach.md](docs/testing-approach.md).

## Security and limits

Masking is heuristic, generated code is only parsed, and tokens should have minimal rights. See [docs/security.md](docs/security.md)
and [SECURITY.md](SECURITY.md). Architecture, gates and artifacts: [docs/architecture.md](docs/architecture.md).

## FAQ

**Do I need an API key?** No for the fake provider and for local models; yes (or a signed-in CLI) for hosted ones.

**Why does the fake run talk about a login page for my requirements?** The fake provider returns fixed text; it checks the machinery only.

**What does exit code 2 mean?** The run stopped for a person: the review asked for clarification or a gate failed twice. Artifacts so far are kept.

**Are the generated tests run?** Never. They are parsed and written to `autotests/`; read them before you run them.

**Will it create tickets by accident?** No: `publish` is a dry run unless you pass `--apply`, and it refuses (dry run included) a run that
stopped for a person, whose review has an open `[blocker]`, or whose files differ from the hashes recorded in `run.json`.

**Is my data safe to send to a hosted model?** Masking removes common personal data and secrets but is not a guarantee; see the security page.

**Can a small local model do this?** It may fail the gates; check it with `req2test eval --provider openai-compatible` first.

## Layout

| Path | Purpose |
|---|---|
| `src/req2test/providers/` | `LLMProvider` interface and backends |
| `src/req2test/export.py` | `req2test export`: the agents and skills as Claude Code subagents and skills ([docs/runtimes.md](docs/runtimes.md)) |
| `src/req2test/agents.py`, `agent_defs/`, `skills/` | the output contract of each agent, its role file and its skill (tasks, algorithm, limits) |
| `src/req2test/gates.py`, `pipeline.py` | quality gates, escalation, orchestration |
| `src/req2test/pii.py` | masking of personal data and secrets |
| `src/req2test/evals/`, `evals/cases/` | eval runner, checks, judge, report, cases |
| `src/req2test/connectors/`, `publish.py` | Confluence, Jira, Qase |
| `src/req2test/telegram_bot.py` | Telegram interface |
| `examples/` | sample requirements and a sample run |

## Roadmap

Planned, not implemented yet:

- skills for reusable agent behaviours;
- a prompt-injection detector in front of the agents;
- live checks of the connectors against real workspaces and a published provider comparison.

## License

All rights reserved. The source is published for viewing only: you may read it, but you may not copy, modify, run, redistribute
or reuse it, or use it to train models, without the author's written permission. See [LICENSE](LICENSE).

Contributing and the release checklist: [CONTRIBUTING.md](CONTRIBUTING.md).
