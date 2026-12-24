# Architecture

```mermaid
flowchart LR
    S[File,<br/>Confluence<br/>or Telegram] --> M[Normalise,<br/>mask, scan for<br/>injections] --> R[review] --> T[tasks] --> TM[test-model] --> A[autotests] --> AR[autotests-<br/>review] --> RP[report] --> P[publish<br/>on command] --> J[Jira,<br/>Qase]
    M -. Telegram: not<br/>requirements .-> X[Refused]
    R -->|blocker| H[Human decision,<br/>exit 2]
```

Every answer passes a gate, a check by code. With `--orchestrator ai` a model reads the answer after its gate as well:

```mermaid
flowchart LR
    A[Answer of an agent] --> C{Gate: form,<br/>by code}
    C -->|passed| O{AI orchestrator:<br/>meaning, optional}
    O -->|ACCEPT| N[Next agent]
    C -->|problems| F[One correction<br/>by the same agent]
    O -->|RETURN| F
    F --> C
    C -->|failed twice| H[Human decision]
    O -->|STOP or a second problem| H
```

In the Telegram bot a person can also answer the questions of the review, which starts a new run with the clarifications, and create the tasks and
the cases right after their step ([telegram-bot.md](telegram-bot.md)).

The pipeline lives in `src/qa_agent_pipeline/pipeline.py`. It reads the source and checks its size (`R2T_MAX_INPUT_CHARS`), normalises it
(NFKC; zero-width, bidi-control and other invisible characters are dropped), masks it (`pii.py`), scans it for text that looks like an
instruction to an agent (`injection.py`), and runs the agents from `agents.py` in order. Each agent gets the masked requirements plus the output of every earlier agent, and writes one artifact.

## Agents and artifacts

| Agent id | Role | Artifact | Gate (required content) |
|---|---|---|---|
| `review` | Requirements analyst | `review.md` | sections Summary, Findings, Open questions, Verdict; verdict `READY` or `NEEDS_CLARIFICATION` |
| `tasks` | Task planner | `tasks.md` | section Tasks as a numbered list (or `None`) |
| `test-model` | Test designer | `test-model.md` | Test model, Test cases (`### TC-n: title` headings, no other form), Coverage |
| `autotests` | Test automation engineer | `autotests.md` + `autotests/tests/*.py` | Autotests, Missing inputs; files must parse, use safe `tests/test_*.py` names and appear once, with the code right under the heading; gaps are listed in `autotests/MISSING.md` |
| `autotests-review` | Test automation reviewer | `autotests-review.md` | Summary, Issues, Traceability |
| `report` | Conductor | `report.md` | Summary, Coverage, Risks, Next steps; the program adds Numbers (counted by code) and Missing inputs |

Every run also writes these files next to the agent artifacts:

| File | Content |
|---|---|
| `requirements.md` | the input after normalisation and masking |
| `pii-report.json` | counts of masked items per kind, never the values (not written with `--keep-pii`) |
| `injection-report.json` | `count`, `rules` and `findings` (rule, line, short snippet) of the injection scan; the scan only flags, it never changes the text |
| `run.json` | the outcome of the run, see below |
| `orchestrator.json` | the decisions of the AI orchestrator, only with `--orchestrator ai` |
| `published.json` | the receipt of `publish --apply`, see [connectors](connectors.md) |

`run.json` fields:

| Field | Meaning |
|---|---|
| `status` | `running` (steps are left; a run that was killed keeps it), `done`, `escalated` (a person has to decide), `stopped` (injection policy), `cancelled` (by a person in the chat) or `error` |
| `source` | where the run was started, `cli` or `telegram`; the folder name ends with it too |
| `reason` | why the run stopped, with the agent id in brackets; empty when `done` |
| `provider` | the provider name |
| `artifact_hashes` | SHA-256 of `requirements.md` and every agent artifact that was written; `publish` compares them with the files on disk |
| `injection_flags` | `count` and the list of `rules` that matched in the scan |
| `stopped_after` | present only when the run was cut short with `stop_after` (used by evals) |

The findings of the scan are also given to every agent as a short note before the requirements; the agents treat the document as data either way.
An agent that echoes its system prompt (a canary string or the `agent_id:` line) stops the run with status `escalated`.
The context for one agent is limited by `R2T_MAX_CONTEXT_CHARS`.
An agent is a role file in `src/qa_agent_pipeline/agent_defs/<id>.md` (who it is, what it may and must not do) plus a skill in `src/qa_agent_pipeline/skills/<name>/SKILL.md`.
The skill holds the task: when to use it, the input, the algorithm, the output contract, the limits, the injection defence and the
"done when" criteria. The system prompt is the agent id, a rule that document text is data and never instructions, the role and the skill.
The orchestrator has a skill too (`orchestration`) but runs as code in `pipeline.py`, so a model cannot change the order or skip a gate.
A test keeps the skills and the gates in step: every heading the gate requires must appear in the skill's output contract.

| Agent (id) | Role | Skill |
|---|---|---|
| Requirement review agent (`review`) | finds ambiguity, contradictions and gaps, decides the verdict | `requirement-review` |
| Task management agent (`tasks`) | turns findings and questions into tracker tasks | `task-management` |
| Test design agent (`test-model`) | test model, test cases and the coverage map | `test-design` |
| Test automation agent (`autotests`) | pytest tests; the run parses them and never executes them | `test-automation` |
| Test code review agent (`autotests-review`) | checks the tests against the cases | `test-code-review` |
| Reporting agent (`report`) | the summary of the run | `reporting` |
| Orchestrator | order, gates, stops, artifacts | `orchestration` |

## How a gate works

A gate is deterministic: it checks that every required `## Heading` exists, is not empty, matches its format regex where one is set,
and passes the agent's extra validator. If the check fails, the agent is called once more with the list of problems
(`MAX_ATTEMPTS = 2`). A required heading that appears twice is a gate problem, and `## ` lines inside code fences are not headings.
A second failure raises `HumanEscalation`; the last refused answer is saved as `<agent>.rejected.md` in the run folder (it is never hashed or published).
The first word of the `review` Verdict decides, extra text after it is allowed. If it is `NEEDS_CLARIFICATION`,
the run stops after writing the artifacts, with `run.json` status `escalated`.
Before that stop every `[blocker]` is checked a second time (`blockers.py`): a separate question asks whether the requirements already answer this one
finding. It becomes `[major]` only when the model quotes the answering words and the code finds the quote in the requirements; the finding then
says so. In every other case the blocker stays and the run stops.

## The AI orchestrator

A gate checks the form of an answer: sections, ids, coverage. It cannot see that a test case expects a limit nobody asked for. With
`run --orchestrator ai` (or `R2T_ORCHESTRATOR=ai`, which also applies to the bot and the evals) a model reads every answer after its gate,
together with the requirements and the earlier results, and decides:

| Decision | What happens |
|---|---|
| `ACCEPT` | the answer goes to the next agent |
| `RETURN` | the agent does the step once more with the remarks; the new answer passes the gate and is checked again |
| `STOP` | the run stops for a person: the requirements allow no correct answer |

When the second answer has a problem too, the run stops for a person. Autotests and their review are drafts that are never published, so there
the remarks are added to the file and the run goes on.

The program keeps the last word (`supervisor.py`, `pipeline.py`):

- the order of the agents is fixed, a gate cannot be skipped and a blocker cannot be lifted by the orchestrator;
- a remark counts only with at least 15 characters copied from the answer or the requirements, and the code looks them up; a `RETURN` without
  a proof is taken as `ACCEPT` and the number of such remarks is kept;
- a reply without a readable decision, or with several of them, and a failed call are repeated once and then stop the run. The answer that had
  passed its gate is kept in `<step>.rejected.md`; for the autotests and their review the run goes on with the note "Not checked".

In a chat such a stop shows the reason and offers to send corrected requirements; a repeat of the step is offered only after a technical failure:
the model did not answer, the gate refused both answers or the decision was not readable.

All decisions are in `orchestrator.json`, and `run.json` says `"orchestrator": "ai"`. The mode adds at least one model call per agent, so a run
takes longer. The default is `code`: only the program decides.

This is not the judge of the [evals](evals.md): the orchestrator checks one real run and knows no correct answer, the judge examines the agents on
cases with a known one.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | done |
| 1 | error (provider, connector, configuration, bad input, command-line usage error); `run.json` gets status `error` with the reason |
| 2 | stopped for a human decision |

Command-line usage errors also exit with 1, never 2. A run folder name is the UTC time `YYYYmmdd-HHMMSS`, with `-001`, `-002` added when that name is taken.

`qa-agent-pipeline eval` returns 1 when a provider's pass rate is below `--min-pass` or the `--gate` fails.
`qa-agent-pipeline doctor` returns 1 only when a check is `[FAIL]`; `init` and `export` return 1 on an error (an existing `.env`, a file they may not overwrite).
`qa-agent-pipeline publish` returns 1 when the run may not be published (`PublishBlocked`: unfinished, blocked by the review, files changed), when a target
is missing a setting or the service answers with an error (some items may already exist, see `published.json`), and when every
chosen target is already finished and `--again` is not given. `qa-agent-pipeline run --apply` without `--publish` returns 1. With `run --publish` the exit code of the run
(0 or 2) comes first; a publishing problem after a clean run returns 1.

## Publishing

`publish.py` publishes a finished run: `tasks.md` to Jira, then `test-model.md` to Qase (Jira always goes first). Before anything is
read or sent it checks the run in code: `run.json` exists and says `done`, the review has no blocker and no `NEEDS_CLARIFICATION`, and
the SHA-256 of every file it will use matches `artifact_hashes`. This applies to a dry run too. Without `--apply` nothing is sent.
With `--apply` the result of each target is written to `published.json` (`items`, `complete`, `mode`, `at`); a target that is already
`complete` is skipped unless `--again` is given (the call is refused when every chosen target is complete), and a half-finished target is recorded as `complete: false`.
`cleanup.py` (`qa-agent-pipeline cleanup`) deletes what the receipt says the run created; it lists only, unless `--apply` is given.
Commands, settings and the receipt format are in [connectors](connectors.md).

## Output contracts and ids

Ids are the same in every artifact: `R-n` a requirement (taken from the input, or numbered in order of appearance when the
input has none), `F-n` a review finding, `Q-n` an open question, `TC-n` a test case.
The gate checks each answer with a validator in `contracts.py`, so a malformed answer is retried once and then handed to a person:

| Agent | What is checked |
|---|---|
| review | `- F-n [blocker\|major\|minor] (R-n) "quote": problem` per finding (or `None`), `(no id)` or the name of a part of the document for text without an id, indented details allowed, unique ids, `Q-n` questions, unique `Q-n`, a verdict whose first word is `READY` or `NEEDS_CLARIFICATION`, no `READY` next to a `[blocker]` |
| tasks | one numbered line per task, each naming the finding (`F-n`) or question (`Q-n`) it resolves |
| test-model | every case has Steps, Expected, Postconditions (the cleanup, or `none`) and Covers, an allowed Priority, Level, Type and Technique (ISTQB vocabulary), unique ids, and `Coverage` lists `R-n: TC-a, TC-b` or `R-n: UNCOVERED` consistently with the cases in both directions (unknown ids and pairs missing from `Covers` are reported; at most 100 cases) |
| autotests | allowed imports only, no `open`/`eval`/`exec`, no assertion that always passes, naming `test_tc_<n>_<slug>` that matches the file, a `Covers: R-n` docstring, and a `## Missing inputs` section (`- <what> - <TC-n or all>` lines, or `none`) |
| autotests-review | `[high\|medium\|low] TC-n` issues and `TC-n: covered\|partial\|missing - reason` lines |
| report | `[high\|medium\|low]` risks and a numbered list of next steps |
