# The assignment and where it is done

The original text: [assignment.pdf](assignment.pdf) (in Russian). The table follows its nine points.

| # | Required | Done in | How to see it |
|---|---|---|---|
| 1 | Confluence, a task tracker and a test management system, through MCP or an API | [`connectors/`](../src/qa_agent_pipeline/connectors), [connectors.md](connectors.md) | `run confluence:<page>`, `publish <run> --apply` |
| 2 | Three agents: requirement review, task management, test design | [`agent_defs/`](../src/qa_agent_pipeline/agent_defs), [`agents.py`](../src/qa_agent_pipeline/agents.py) | the three required ones and three more: autotests, their review, the report |
| 3 | Skills for every agent: tasks, algorithm, limits | [`skills/`](../src/qa_agent_pipeline/skills) | one folder per agent |
| 4 | An orchestrator that runs the stages and passes the results on | [`pipeline.py`](../src/qa_agent_pipeline/pipeline.py), [architecture.md](architecture.md) | `run.json` of any run; `run --orchestrator ai` adds an AI check of every answer |
| 5 | Confluence → analysis → quality gate → tasks in Jira → test model and cases in Qase | [`pipeline.py`](../src/qa_agent_pipeline/pipeline.py), [`gates.py`](../src/qa_agent_pipeline/gates.py), [`publish.py`](../src/qa_agent_pipeline/publish.py) | `run confluence:<page> --publish --apply` |
| 6 | Error handling, protection from prompt injection, no tasks or cases when the requirements have blockers | [`blockers.py`](../src/qa_agent_pipeline/blockers.py), [`injection.py`](../src/qa_agent_pipeline/injection.py), [security.md](security.md) | `run` on [contradicting rules](../examples/corpus/08-discount-rules.md) with a real model stops after the review (`fake` gives the same answers to any document) |
| 7 | A golden dataset of at least six cases | [`evals/cases/`](../evals/cases) | 48 cases: correct, ambiguity, contradiction, boundary, injection, critical, and also hallucination and rephrasing |
| 8 | Automated evaluation of expected and forbidden behaviour with an LLM as a judge | [`evals/`](../src/qa_agent_pipeline/evals), [evals.md](evals.md) | `eval --judge <provider> --repeats 3 --gate` |
| 9 | Saved artifacts and a final report with the pass rate | [`report.py`](../src/qa_agent_pipeline/evals/report.py), [a run on a real model](../examples/real-run/README.md), [evaluation report](eval-report/2026-12-23.md) | pass rate 95 % (137 of 144); the stricter `--gate` was not passed because of one category, the report says why; `eval --out <folder>` writes the report |

## Decisions to know about

- **The agents run in an environment of their own.** The assignment names a ready-made one; here the program calls the models itself, so the gates,
  the order of the steps and the limits of every agent are enforced by code and work the same with any model ([providers.md](providers.md)).
  The same agents and skills can be exported to a ready-made environment, Claude Code ([runtimes.md](runtimes.md)).
- **The order of the steps is kept by code**, so a document cannot talk a model into skipping one. The program gives every agent the requirements and
  the results of the earlier agents, checks the form of each answer, asks once for a correction and stops for a person. With `--orchestrator ai`
  an AI orchestrator also compares the meaning of each answer with the requirements and accepts it, returns it once or stops the run
  ([architecture.md](architecture.md)). `export` writes one more orchestrator, for Claude Code, where it calls the same agents as subagents.
- **The judge is not a step of a run.** It evaluates the agents on the golden dataset (point 8). Inside a run the quality gate is code and
  gives the same result every time; the AI orchestrator, when it is on, does not know the right answer and never replaces the gate.
- **On the command line the items are created after all agents have finished**, tasks in Jira first, cases in Qase second. When an agent
  fails halfway, no unfinished set of tasks is left in the tracker. The Telegram bot can create them during the run: the tasks right after
  their step and the cases after theirs, only when a person pressed the button for it ([telegram-bot.md](telegram-bot.md)).
