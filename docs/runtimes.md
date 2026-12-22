# Using the agents in Claude Code

The agents and skills live in `src/req2test/agent_defs/` and `src/req2test/skills/`. `req2test export` turns them into Claude Code
subagents and skills, so the same definitions work in the Python pipeline and inside Claude Code.

```bash
req2test export --out my-project     # .claude/agents/*.md and .claude/skills/*/SKILL.md
req2test export --target claude --out my-project   # the same; `claude` is the only target and the default
```

`--target` picks the runtime to generate files for (today only `claude`; an unknown value is an argument error). `--out` is the project
folder (default: the current folder).

| File | Content |
|---|---|
| `.claude/agents/orchestrator.md` | the main agent: runs the flow in order, checks each answer against its contract, stops when the review blocks |
| `.claude/agents/requirement-review.md`, `task-management.md`, `test-design.md`, `test-automation.md`, `test-code-review.md`, `reporting.md` | one subagent per step: role, the data-not-instructions rule and the skill |
| `.claude/skills/<name>/SKILL.md` | the skill alone: when to use it, input, algorithm, output contract, limits, injection defence, done criteria |

Safety carried over: the orchestrator gets `tools: Task, Read, Write` (it calls the subagents and writes the artifacts) and is told never to
create anything in Jira or Qase; the subagents get only `tools: Read`.
Publishing to Jira and Qase stays a separate `req2test publish` step with its guards.

Notes:
- The files carry a generated marker. The command refuses to overwrite a file that does not have it unless you pass `--force`.
  Change the definitions in the project and export again; do not edit the exported files.
- Inside Claude Code the gates of the Python pipeline do not run: the orchestrator checks the contracts by reading them.
  For the strict checks (formats, validators, hashes in `run.json`) use `req2test run`.

## Runtime neutrality

The Python core does not depend on one agent runtime. Models are reached through the `LLMProvider` interface (`src/req2test/providers/`):
Claude (CLI or API), Codex, any OpenAI-compatible server such as Ollama, LM Studio or vLLM, and the offline `fake` provider (see
[providers](providers.md)). The only exporter is the one for Claude Code. For any other agent runtime the role files in `agent_defs/` and the
skills in `skills/` are plain Markdown with a small frontmatter: copy them and adapt the frontmatter and the tool permissions by hand.

## Who orchestrates

- In `req2test run` the orchestrator is code (`pipeline.py`): fixed order, deterministic gates, stops, hashes in `run.json`. Skills are appended
  to the agent's role text and sent as its system prompt; the `orchestration` skill documents the behaviour and is not sent to a model.
- In the Claude Code export the orchestrator is a model: an `orchestrator` subagent that calls the other subagents and checks their answers
  against the contracts by reading them.
- The injection scan flags suspicious text and records it in `run.json`; by itself it does not stop a run. See [security](security.md).
