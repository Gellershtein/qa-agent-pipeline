# Using the agents in Claude Code

The agents and skills live in `src/qa_agent_pipeline/agent_defs/` and `src/qa_agent_pipeline/skills/`. `qa-agent-pipeline export` turns them into Claude Code
subagents and skills, so the same definitions work in the Python pipeline and inside Claude Code.

```bash
qa-agent-pipeline export --out my-project     # .claude/agents/*.md and .claude/skills/*/SKILL.md
qa-agent-pipeline export --target claude --out my-project   # the same; `claude` is the only target and the default
```

`--target` picks the runtime to generate files for (today only `claude`; an unknown value is an argument error). `--out` is the project
folder (default: the current folder).

| File | Content |
|---|---|
| `.claude/agents/orchestrator.md` | the main agent: runs the flow in order, checks each answer against its contract, stops when the review blocks |
| `.claude/agents/requirement-review.md`, `task-management.md`, `test-design.md`, `test-automation.md`, `test-code-review.md`, `reporting.md` | one subagent per step: role, the data-not-instructions rule and the skill |
| `.claude/settings.json` | permissions enforced by Claude Code: what the agents may read and write, everything else is refused |
| `.claude/skills/<name>/SKILL.md` | the skill alone: when to use it, input, algorithm, output contract, limits, injection defence, done criteria |

### Permissions

`.claude/settings.json` works as an allow-list (`defaultMode: dontAsk` refuses whatever is not allowed):

```json
"permissions": {
  "defaultMode": "dontAsk",
  "allow": ["Task", "Read(./**)", "Edit(./artifacts/**)"],
  "deny": ["Bash", "WebFetch", "WebSearch", "NotebookEdit", "mcp__*",
           "Read(./.env)", "Read(./.env.*)", "Read(./**/.env)", "Read(./**/*.pem)", "Read(./**/*.key)", "Read(~/**/.ssh/**)",
           "Edit(./.claude/**)", "Edit(./.env)"]
}
```

The rules cover the whole session in that folder, your own prompts included. Claude Code applies the `deny` part at once and the `allow` part
only after you have opened the folder interactively and accepted the trust question; until then nothing can be written. For an unattended
run pass the same rules on the command line:

```bash
claude -p --agent orchestrator --setting-sources project --strict-mcp-config \
  --allowedTools "Task,Read(./**),Edit(./artifacts/**)" "Run the full flow on requirements.md"
```

A `settings.json` that you already have is never changed, not even with `--force`: the command warns you, and you add the block yourself.

### What else is carried over

Safety: the orchestrator gets `tools: Task, Read, Write` (it calls the subagents and writes the artifacts) and is told never to
create anything in Jira or Qase; the subagents get only `tools: Read`.
Publishing to Jira and Qase stays a separate `qa-agent-pipeline publish` step with its guards.

Notes:
- The files carry a generated marker. The command refuses to overwrite a file that does not have it unless you pass `--force`.
  Change the definitions in the project and export again; do not edit the exported files.
- Inside Claude Code the gates of the Python pipeline do not run: the orchestrator checks the contracts by reading them.
  For the strict checks (formats, validators, hashes in `run.json`) use `qa-agent-pipeline run`.

## Runtime neutrality

The Python core does not depend on one agent runtime. Models are reached through the `LLMProvider` interface (`src/qa_agent_pipeline/providers/`):
Claude (CLI or API), Codex, any OpenAI-compatible server such as Ollama, LM Studio or vLLM, and the offline `fake` provider (see
[providers](providers.md)). The only exporter is the one for Claude Code. For any other agent runtime the role files in `agent_defs/` and the
skills in `skills/` are plain Markdown with a small frontmatter: copy them and adapt the frontmatter and the tool permissions by hand.

## Who orchestrates

- In `qa-agent-pipeline run` the orchestrator is code (`pipeline.py`): fixed order, deterministic gates, stops, hashes in `run.json`. Skills are appended
  to the agent's role text and sent as its system prompt; the `orchestration` skill documents the behaviour and is not sent to a model.
- In the Claude Code export the orchestrator is a model: an `orchestrator` subagent that calls the other subagents and checks their answers
  against the contracts by reading them.
- The injection scan flags suspicious text and records it in `run.json`; by itself it does not stop a run. See [security](security.md).
