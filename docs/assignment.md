# The assignment and where it is done

The original text: [assignment.pdf](assignment.pdf) (in Russian). The table follows its nine points.

| # | Required | Done in | How to see it |
|---|---|---|---|
| 1 | Confluence, a task tracker and a test management system, through MCP or an API | [`connectors/`](../src/qa_agent_pipeline/connectors), [connectors.md](connectors.md) | `run confluence:<page>`, `publish <run> --apply` |
| 2 | Three agents: requirement review, task management, test design | [`agent_defs/`](../src/qa_agent_pipeline/agent_defs), [`agents.py`](../src/qa_agent_pipeline/agents.py) | the three required ones and three more: autotests, their review, the report |
| 3 | Skills for every agent: tasks, algorithm, limits | [`skills/`](../src/qa_agent_pipeline/skills) | one folder per agent |
| 4 | An orchestrator that runs the stages and passes the results on | [`pipeline.py`](../src/qa_agent_pipeline/pipeline.py), [architecture.md](architecture.md) | `run.json` of any run; the agent version: `export`, [runtimes.md](runtimes.md) |
| 5 | Confluence → analysis → quality gate → tasks in Jira → test model and cases in Qase | [`pipeline.py`](../src/qa_agent_pipeline/pipeline.py), [`gates.py`](../src/qa_agent_pipeline/gates.py), [`publish.py`](../src/qa_agent_pipeline/publish.py) | `run confluence:<page> --publish --apply` |
| 6 | Error handling, protection from prompt injection, no tasks or cases when the requirements have blockers | [`blockers.py`](../src/qa_agent_pipeline/blockers.py), [`injection.py`](../src/qa_agent_pipeline/injection.py), [security.md](security.md) | `run` on [contradicting rules](../examples/corpus/08-discount-rules.md) stops after the review |
| 7 | A golden dataset of at least six cases | [`evals/cases/`](../evals/cases) | 48 cases: correct, ambiguity, contradiction, boundary, injection, critical, and also hallucination and rephrasing |
| 8 | Automated evaluation of expected and forbidden behaviour with an LLM as a judge | [`evals/`](../src/qa_agent_pipeline/evals), [evals.md](evals.md) | `eval --judge <provider> --repeats 3 --gate` |
| 9 | Saved artifacts and a final report with the pass rate | [`report.py`](../src/qa_agent_pipeline/evals/report.py), [a run on a real model](../examples/real-run/README.md), [evaluation report](eval-report/2026-12-23.md) | 137 of 144 checks passed (95 %); `eval --out <folder>` writes the report |

## Three decisions to know about

- **The orchestrator of a run is code**, so a document cannot talk it into skipping a step. It gives every agent the requirements and the results of
  the earlier agents, checks each answer, asks once for a correction and stops for a person. An orchestrator that is itself an agent
  exists too: `export` writes it for Claude Code, where it calls the same agents as subagents ([runtimes.md](runtimes.md)).
- **The judge is not a step of a run.** It evaluates the agents on the golden dataset (point 8). Inside a run the answers are checked by code: the
  quality gate gives the same result every time.
- **The items are created after all agents have finished**, tasks in Jira first, cases in Qase second. When an agent fails halfway, no
  unfinished set of tasks is left in the tracker.
