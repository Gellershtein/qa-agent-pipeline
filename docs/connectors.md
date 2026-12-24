# Connectors

One Atlassian site and one personal API token serve Confluence (read) and Jira. Settings come from the environment or `.env`.

| Variable | Used by | Notes |
|---|---|---|
| `JIRA_BASE_URL` (or `JIRA_URL`) | Jira REST, Confluence | for example `https://x.atlassian.net` |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | Jira REST, Confluence | one token for both |
| `JIRA_PROJECT` | Jira | project key, for example `PROJ` |
| `CONFLUENCE_URL`, `CONFLUENCE_EMAIL`, `CONFLUENCE_API_TOKEN` | Confluence | optional; fall back to the `JIRA_*` values |
| `JIRA_ISSUE_TYPE` | Jira | issue type of the created tasks (default `Task`) |
| `R2T_JIRA_MCP_TOOLS` | Jira MCP mode | allowed MCP tool names, comma-separated (only `mcp__<server>__create...` names, no wildcards) |
| `QASE_PROJECT` | Qase | project code, for example `DEMO` |
| `QASE_API_TOKEN` | Qase REST mode only | |
| `R2T_QASE_MCP_TOOLS` | Qase MCP mode | override the allowed MCP tool names |
| `R2T_QASE_MCP_URL` | Qase MCP mode | HTTP endpoint of the Qase MCP server (default: `https://mcp.qase.io/mcp`, the server hosted by Qase) |
| `QASE_SUITE_TITLE` | Qase, both modes | suite that receives the cases (default `qa-agent-pipeline <run folder name>`) |
| `R2T_MCP_CONFIG` | MCP modes | path to an MCP config file passed to `claude --strict-mcp-config`, so the agent sees only the servers in it; without it the config is generated from the Jira URL or the Qase URL. The agent runs in an empty folder: write absolute paths inside the file |
| `R2T_HTTP_TIMEOUT` | REST modes, Confluence | request timeout in seconds (default `30`) |
| `R2T_HTTP_RETRIES` | REST modes, Confluence | retries after a transient error (default `3`) |
| `R2T_MAX_SOURCE_CHARS` | Confluence | the page text is cut after this many characters, with a warning at the top (default `200000`) |
| `R2T_MAX_INPUT_CHARS` | `run` | longest accepted requirements text (default `200000`) |
| `R2T_MAX_CONTEXT_CHARS` | `run` | longest context for one agent (default `400000`) |
| `R2T_MAX_ITEMS` | `publish` | most tasks or cases created in one go (default `100`) |

The model and provider variables are in [providers](providers.md). `qa-agent-pipeline init` creates a local `.env` from `.env.example` (it never
overwrites an existing one and makes the file readable by you only); `qa-agent-pipeline doctor` shows which of these settings are present.

## Confluence (source)

```bash
qa-agent-pipeline run confluence:<page id or URL>
```

Read-only, REST API v2. The page text is treated as data, like any requirements file.

## Jira (tasks)

```bash
qa-agent-pipeline publish runs/<timestamp> --to jira                    # dry run
qa-agent-pipeline publish runs/<timestamp> --to jira --apply            # MCP mode (default)
qa-agent-pipeline publish runs/<timestamp> --to jira --jira-mode rest --apply
```

MCP mode starts `claude -p` allowed to use only the Atlassian create-issue tool; connect the server once
(`claude mcp add --transport http atlassian https://mcp.atlassian.com/v2/mcp`, then sign in with `/mcp`).
REST mode calls API v3 directly.

## Qase (test cases)

```bash
qa-agent-pipeline publish runs/<timestamp> --to qase --apply            # MCP mode (default)
qa-agent-pipeline publish runs/<timestamp> --to qase --qase-mode rest --apply
```

Cases carry preconditions, steps, expected result, postconditions (the cleanup after the test), priority, type and tags: the requirements, the test level and the design technique. MCP mode starts `claude -p` allowed to use only the
two Qase tools that create a case or a suite; it cannot edit or delete. Connect the server once
(`claude mcp add --transport http qase https://mcp.qase.io/mcp`, then sign in with `/mcp`). The hosted server signs in with a Qase account and
needs no API token, but Qase serves it only on paid plans and during a trial. REST mode calls the API with `QASE_API_TOKEN`.

If the MCP tools do not load because the connection dropped, the call is repeated up to three times. It is repeated only when the event stream
shows that no tool was available and none was called, so a repeat cannot create duplicates.

## Publishing

```bash
qa-agent-pipeline run examples/requirements.md --publish                 # a clean run, then a dry run for Jira and Qase
qa-agent-pipeline run my-requirements.md --publish jira --apply          # only Jira, for real
qa-agent-pipeline run my-requirements.md --publish jira qase --apply     # both
qa-agent-pipeline publish runs/<timestamp>                               # a finished run, dry run
qa-agent-pipeline publish runs/<timestamp> --to qase --apply
qa-agent-pipeline publish runs/<timestamp> --apply --again               # repeat targets that already finished
```

`--publish` with no target means both. `--apply` is only valid together with `--publish` on `run` (otherwise `error: --apply needs --publish`, exit 1).
`publish` takes `--to jira qase` (default both), `--jira-mode` and `--qase-mode` (`mcp` or `rest`, default `mcp`).

### Cleaning up after a run

```bash
qa-agent-pipeline evidence --sign-in                            # once: sign in to Jira and Qase in a Chrome window, then quit it
qa-agent-pipeline evidence runs/<timestamp>                     # a screenshot of every created item, into runs/<timestamp>/evidence
qa-agent-pipeline cleanup runs/<timestamp>                      # list what this run created, delete nothing
qa-agent-pipeline cleanup runs/<timestamp> --apply              # delete it from Jira and Qase; cannot be undone
qa-agent-pipeline cleanup runs/<timestamp> --from qase --apply  # only Qase
```

Only keys that `published.json` lists as created by this run are deleted; items it found already there are left alone. Every deleted key is
written to `published.json` under `cleanup`, so a repeated command continues where the last one stopped. A key of another project is refused
before the first deletion. Both services are cleaned through their REST APIs, so `JIRA_*` and `QASE_API_TOKEN` are needed even when the
run was published by an agent. An issue without the `qa-agent-pipeline` label, or a case without that tag, is not deleted. The empty Qase suite of the
run stays.

After the first sign-in `publish --apply` and `run --publish --apply` take the screenshots by themselves; a failure there is a warning, the items stay published.
`cleanup --apply` deletes nothing until every item has an intact screenshot; `--without-evidence` skips this check. Screenshots need
`pip install '.[browser]'` and Google Chrome. The command opens only the pages of the items in the receipt and never clicks or
types. The signed-in session is kept in a browser profile outside the project (`R2T_BROWSER_PROFILE`, default `~/.qa-agent-pipeline/browser`): whoever can read
that folder can open the account, so delete it when it is no longer needed. The pictures show names and avatars of the project members; they stay in the run
folder, which git ignores.

There is no agent mode here on purpose: the Qase MCP server asks a person to confirm every deletion, and an unattended agent cannot answer.
When the Qase plan does not include the API, the command deletes nothing in Qase and prints what to delete by hand: the suite `qa-agent-pipeline <timestamp>` that holds all cases of the run, or the listed cases (only the cases when `QASE_SUITE_TITLE` is set, because other runs can use that suite).

### What publishing does, in order

1. **Checks.** The run must have `run.json` with `status: done` (the bot may also publish the finished steps of a run that is `running`), a review without a blocker, and files whose SHA-256 matches
   `artifact_hashes`. Otherwise `publish` refuses (exit 1). This also applies to a dry run.
2. **Settings.** Even a dry run builds the connector, so the settings must exist: `JIRA_PROJECT` for Jira in MCP mode (`error: set JIRA_PROJECT (see .env.example)`),
   `QASE_PROJECT` for Qase in MCP mode. REST mode needs more: `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT` for Jira and
   `QASE_API_TOKEN`, `QASE_PROJECT` for Qase. Dummy values are enough for a dry run: nothing is sent.
3. **Order.** Jira first (`tasks.md`), then Qase (`test-model.md`).
4. **Repeat guard.** With `--apply` and without `--again`, a target that `published.json` marks `complete` is skipped and the others are
   published; when every chosen target is complete the command is refused
   (`... already published from this run (see published.json); use --again to repeat it`). A dry run is never refused for this reason.
5. **Receipt.** After each target `published.json` is written in the run folder; an earlier entry of the same target moves to `history`.

```json
{
  "jira": {"items": ["PROJ-1 | Clarify lockout threshold"], "complete": true, "mode": "mcp", "at": "2026-01-01T10:00:00+00:00"},
  "qase": {"items": ["TC-1", "TC-2"], "complete": true, "mode": "rest", "at": "2026-01-01T10:00:05+00:00"}
}
```

`items` are the created ids or titles, `complete` says whether the target finished, `mode` is `mcp` or `rest`, `at` is the UTC time.

If a target fails half-way, the command prints the error and then
`Already created before the failure: <items> (see published.json in the run folder)`, exits with 1, and records the target with
`complete: false`. Remove or keep what was created, fix the cause, and run `publish` again. A REST target recorded as `complete: false` can be repeated
(it skips what it finds); an unfinished MCP target is refused until you check the remote project and pass `--to <target> --again`
(`--again` without `--to` repeats the finished target too).

## Duplicates, partial failures and the receipt

- **Addresses.** `JIRA_BASE_URL` and the Qase URL must be `https://` (plain `http://` only for `localhost`); the
  same goes for `R2T_OPENAI_BASE_URL`. HTTP redirects are never followed, so a token cannot travel to another host.
- **Duplicates, REST.** Jira looks for an issue with the same summary and label in the project; two tasks of one run with the same
  summary stay two issues. A search answer without a list stops the write. Qase looks inside the
  run's suite (`qa-agent-pipeline <run>`) for a case with the same title and steps; a case with the same `TC-n` but another title
  or steps (for example from an earlier run) is a different case and is created. Items found this way are listed as
  `(exists) KEY` and kept in the receipt under `existing`.
- **Duplicates, MCP.** The agent only has create tools, so it cannot look for what exists. The answer is checked line
  by line: only `KEY-n | title` and `FAILED | title | reason` lines count, every key must belong to `JIRA_PROJECT` /
  `QASE_PROJECT`, none may repeat, and there must be one per item. If some items were created and others failed, the
  created keys are recorded and an unfinished MCP target is refused on the next `--apply` until you check the remote
  project and pass `--again`.
- **What the agent did, not what it says.** The program reads the tool calls recorded by the runtime. Fewer successful create calls
  than reported keys, a key that no call returned, an item more than asked for or an item in another project is an error, and the receipt
  gets the keys from the results of the calls.
- **Before an MCP write** the target is recorded with `complete: false`, so even a killed process leaves a receipt. The entry is removed
  again only when it is certain that nothing was created (the tools did not load, a setting is missing).
- **Half-way failures.** A write that stops (an API error, or an answer of the wrong shape) is reported with the keys
  already created and written to `published.json` with `"complete": false`. A REST write puts every new key there at once, so an
  interrupted one can be cleaned up too. `cleanup` warns when the last publish of a target did not finish.
- **Receipt.** `published.json` holds, per target, `items`, `complete`, `mode`, `at` and, after a repeat, `history`:
  the earlier entries, oldest first. Settings of every selected target are checked before the first write.

## Dry run and a safe first check

`publish` without `--apply` only prints the items. A careful first live check:

1. Create a throwaway test project (`DEMO` in Qase, `PROJ` in Jira) and a token limited to it.
2. Run `qa-agent-pipeline run examples/requirements.md --provider fake`, then set the variables the dry run needs
   (`JIRA_PROJECT` and `QASE_PROJECT` in MCP mode; in REST mode also the base URL, email and tokens) and run `qa-agent-pipeline publish <run dir>`.
   Without them the command stops with `error: set JIRA_PROJECT (see .env.example)`. Read the dry-run list.
3. Publish one target with `--apply`, look at the result in the tool, delete it, then try the other target.
4. Only then point the settings at a real project.
