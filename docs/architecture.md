# Architecture

```mermaid
flowchart LR
    S[Source: file or Confluence page] --> M[Mask personal data and secrets]
    M --> R[review] --> G1{gate}
    G1 -->|pass| T[tasks] --> G2{gate}
    G2 -->|pass| TM[test-model] --> G3{gate}
    G3 -->|pass| A[autotests] --> G4{gate}
    G4 -->|pass| AR[autotests-review] --> G5{gate}
    G5 -->|pass| RP[report] --> G6{gate}
    G6 -->|pass| D[(runs/timestamp)]
    G1 -. failed twice or NEEDS_CLARIFICATION .-> H[Human decision, exit 2]
    G2 -.-> H
    G3 -.-> H
    G4 -.-> H
    G5 -.-> H
    G6 -.-> H
    D --> P[publish: dry run by default, --apply to create]
    P --> J[Jira]
    P --> Q[Qase]
```

The pipeline lives in `src/req2test/pipeline.py`. It reads the source, masks it (`pii.py`), and runs the agents from
`agents.py` in order. Each agent gets the masked requirements plus the output of every earlier agent, and writes one artifact.

## Agents and artifacts

| Agent id | Role | Artifact | Gate (required content) |
|---|---|---|---|
| `review` | Requirements analyst | `review.md` | sections Summary, Findings, Open questions, Verdict; verdict `READY` or `NEEDS_CLARIFICATION` |
| `tasks` | Task planner | `tasks.md` | section Tasks as a numbered list (or `None`) |
| `test-model` | Test designer | `test-model.md` | Test model, Test cases (`### TC-n:` blocks), Coverage |
| `autotests` | Test automation engineer | `autotests.md` + `autotests/tests/*.py` | Autotests; files must parse and use safe `tests/test_*.py` names |
| `autotests-review` | Test automation reviewer | `autotests-review.md` | Summary, Issues, Traceability |
| `report` | Conductor | `report.md` | Summary, Coverage, Risks, Next steps |

Every run also writes `requirements.md` (masked), `pii-report.json` (counts only) and `run.json` (status, reason, provider).
An agent is a role file in `src/req2test/agent_defs/<id>.md` plus a skill in `src/req2test/skills/<name>/SKILL.md`.
The skill holds the task: when to use it, the input, the algorithm, the output contract, the limits, the injection defence and the
"done when" criteria. The system prompt is the agent id, a rule that document text is data and never instructions, the role and the skill.
The orchestrator has a skill too (`orchestration`) but runs as code in `pipeline.py`, so a model cannot change the order or skip a gate.
A test keeps the skills and the gates in step: every heading the gate requires must appear in the skill's output contract.

| Agent (id) | Role | Skill |
|---|---|---|
| Requirement review agent (`review`) | finds ambiguity, contradictions and gaps, decides the verdict | `requirement-review` |
| Task management agent (`tasks`) | turns findings and questions into tracker tasks | `task-management` |
| Test design agent (`test-model`) | test model, test cases and the coverage map | `test-design` |
| Test automation agent (`autotests`) | pytest skeletons, parsed and never run | `test-automation` |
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

## Exit codes

| Code | Meaning |
|---|---|
| 0 | done |
| 1 | error (provider, connector, configuration, bad input, command-line usage error); `run.json` gets status `error` with the reason |
| 2 | stopped for a human decision |

Command-line usage errors also exit with 1, never 2. A run folder name is the UTC time `YYYYmmdd-HHMMSS`, with `-001`, `-002` added when that name is taken.

`req2test eval` returns 1 when a provider's pass rate is below `--min-pass`.

## Publishing

`req2test publish runs/<timestamp>` reads `tasks.md` and `test-model.md` and prints what it would create. Nothing is sent without `--apply`.
See [connectors](connectors.md).

## Output contracts and ids

Ids are the same in every artifact: `R-n` a requirement (taken from the input, or numbered in order of appearance when the
input has none), `F-n` a review finding, `Q-n` an open question, `TC-n` a test case.
The gate checks each answer with a validator in `contracts.py`, so a malformed answer is retried once and then handed to a person:

| Agent | What is checked |
|---|---|
| review | `- F-n [blocker\|major\|minor] (R-n) "quote": problem` per finding (or `None`), unique ids, `Q-n` questions, unique `Q-n`, a verdict whose first word is `READY` or `NEEDS_CLARIFICATION`, no `READY` next to a `[blocker]` |
| tasks | one numbered line per task, each naming the finding (`F-n`) or question (`Q-n`) it resolves |
| test-model | every case has Steps, Expected and Covers, unique ids, and `Coverage` lists `R-n: TC-a, TC-b` or `R-n: UNCOVERED` consistently with the cases in both directions (unknown ids and pairs missing from `Covers` are reported; at most 100 cases) |
| autotests | allowed imports only, no `open`/`eval`/`exec`, no assertion that always passes, naming `test_tc_<n>_<slug>` that matches the file, a `Covers: R-n` docstring |
| autotests-review | `[high\|medium\|low] TC-n` issues and `TC-n: covered\|partial\|missing - reason` lines |
| report | `[high\|medium\|low]` risks and a numbered list of next steps |
