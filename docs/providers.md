# Providers

Pick a provider with `--provider` or `R2T_PROVIDER`. `qa-agent-pipeline providers` lists the names.
Settings come from the environment or a local `.env` (see `.env.example`); real environment variables win over `.env`.

| Provider | Needs | Variables |
|---|---|---|
| `fake` | nothing | none |
| `claude` (cli, default) | the `claude` binary, signed in | `R2T_CLAUDE_MODE=cli`, `R2T_CLAUDE_MODEL` |
| `claude` (api) | `pip install -e '.[anthropic]'` | `R2T_CLAUDE_MODE=api`, `R2T_CLAUDE_MODEL`, `ANTHROPIC_API_KEY` |
| `codex` | the `codex` binary, signed in, or `OPENAI_API_KEY` / `CODEX_API_KEY` in the environment | `R2T_CODEX_BIN` (default `codex`) |
| `openai-compatible` | a server with `/v1/chat/completions` | `R2T_OPENAI_BASE_URL`, `R2T_OPENAI_MODEL` (required), `R2T_OPENAI_API_KEY` |

`R2T_CLAUDE_MODEL` also selects the model of the publishing agents in MCP mode (default `claude-sonnet-5-5`).
`R2T_JUDGE` and `R2T_JUDGE_MODEL` choose the judge of `qa-agent-pipeline eval`, see [evals](evals.md).

Check what is set up with `qa-agent-pipeline doctor`: it lists Python, the providers and connectors it can find, says what to do next, and sends
nothing. `qa-agent-pipeline init` creates a local `.env` from `.env.example` (only you can read it; an existing file is never overwritten). Both are described in
[getting-started](getting-started.md). The variables of the connectors and the size limits are in the table in [connectors](connectors.md).

## fake

Deterministic canned answers chosen by agent id. It exists for tests, demos and CI: it proves the mechanics (gates, artifacts, exit codes,
publishing, evals) and says nothing about model quality.

## Claude

CLI mode runs `claude -p` with the agent prompt as the system prompt, and with the user's own configuration, tools and MCP servers switched off,
so the same input behaves the same on any machine. API mode uses the Anthropic SDK.

```bash
qa-agent-pipeline run examples/requirements.md --provider claude
R2T_CLAUDE_MODE=api R2T_CLAUDE_MODEL=<model id> qa-agent-pipeline run examples/requirements.md
```

In API mode an answer may take `R2T_CLAUDE_MAX_TOKENS` tokens (default 16000); an answer that was cut off is an error, not a document.

## Codex

`codex exec -` with the system prompt and the user prompt sent on stdin. It starts in an empty folder and gets no tokens of other systems.
`--ignore-user-config` keeps the personal `config.toml` of Codex out, so the MCP servers connected there are not available to the agents; the
sign-in still works. The model chosen in that file does not apply either: Codex answers with its default model, and there is no variable to choose another one.
The installed Codex must know this flag (0.177 does).
The Telegram bot does not run on Codex, because Codex can read files.

## OpenAI-compatible servers (Ollama, LM Studio, vLLM)

```bash
# Ollama
R2T_OPENAI_BASE_URL=http://localhost:11434/v1 R2T_OPENAI_MODEL=<local model name> \
  qa-agent-pipeline run examples/requirements.md --provider openai-compatible
# LM Studio: http://localhost:1234/v1      vLLM: http://localhost:8000/v1
```

`R2T_OPENAI_MAX_TOKENS` (default 16000) limits one answer; an answer that is cut off at the limit is an error, not a short document.
`R2T_OPENAI_REASONING` is sent as `reasoning_effort` when it is set. Leave it empty first: some reasoning models do not stop reasoning with
`none` but write it into the answer. Such text is cut off up to `</think>`. The model needs a context that holds the requirements and all earlier answers: at least 32,000 tokens. `ollama ps` shows the
context in use, `OLLAMA_CONTEXT_LENGTH` of the Ollama server changes it.
A redirect is not followed, because the API key would go to the new address: set the exact address of the server.

Small local models often fail the structural gates; the run then stops with exit code 2 and the gate's complaint.
Use `qa-agent-pipeline eval --provider openai-compatible` to see how a given model does before trusting it.
