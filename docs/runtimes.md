# Using the agents in Claude Code

The agents and skills live in `src/req2test/agent_defs/` and `src/req2test/skills/`. `req2test export` turns them into Claude Code
subagents and skills, so the same definitions work in the Python pipeline and inside Claude Code.

```bash
req2test export --out my-project     # .claude/agents/*.md and .claude/skills/*/SKILL.md
```

| File | Content |
|---|---|
| `.claude/agents/orchestrator.md` | the main agent: runs the flow in order, checks each answer against its contract, stops when the review blocks |
| `.claude/agents/requirement-review.md`, `task-management.md`, `test-design.md`, `test-automation.md`, `test-code-review.md`, `reporting.md` | one subagent per step: role, the data-not-instructions rule and the skill |
| `.claude/skills/<name>/SKILL.md` | the skill alone: when to use it, input, algorithm, output contract, limits, injection defence, done criteria |

Safety carried over: the orchestrator is told never to publish, and the subagents get the read-only tool (`tools: Read`).
Publishing to Jira and Qase stays a separate `req2test publish` step with its guards.

Notes:
- The files carry a generated marker. The command refuses to overwrite a file that does not have it unless you pass `--force`.
  Change the definitions in the project and export again; do not edit the exported files.
- Inside Claude Code the gates of the Python pipeline do not run: the orchestrator checks the contracts by reading them.
  For the strict checks (formats, validators, hashes in `run.json`) use `req2test run`.
