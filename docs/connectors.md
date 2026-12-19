# Connectors

One Atlassian site and one personal API token serve Confluence (read) and Jira. Settings come from the environment or `.env`.

| Variable | Used by | Notes |
|---|---|---|
| `JIRA_BASE_URL` (or `JIRA_URL`) | Jira REST, Confluence | for example `https://x.atlassian.net` |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | Jira REST, Confluence | one token for both |
| `JIRA_PROJECT` | Jira | project key, for example `PROJ` |
| `CONFLUENCE_URL`, `CONFLUENCE_EMAIL`, `CONFLUENCE_API_TOKEN` | Confluence | optional; fall back to the `JIRA_*` values |
| `R2T_JIRA_MCP_TOOLS` | Jira MCP mode | override the allowed MCP tool names |
| `QASE_PROJECT` | Qase | project code, for example `DEMO` |
| `QASE_API_TOKEN` | Qase REST mode only | |
| `R2T_QASE_MCP_TOOLS` | Qase MCP mode | override the allowed MCP tool names |
| `R2T_QASE_MCP_URL` | Qase MCP mode | HTTP endpoint of the Qase MCP server (or set `R2T_MCP_CONFIG` to a config file) |

## Confluence (source)

```bash
req2test run confluence:<page id or URL>
```

Read-only, REST API v2. The page text is treated as data, like any requirements file.

## Jira (tasks)

```bash
req2test publish runs/<timestamp> --to jira                    # dry run
req2test publish runs/<timestamp> --to jira --apply            # MCP mode (default)
req2test publish runs/<timestamp> --to jira --jira-mode rest --apply
```

MCP mode starts `claude -p` allowed to use only the Atlassian create-issue tool; connect the server once
(`claude mcp add --transport http atlassian https://mcp.atlassian.com/v2/mcp`, then sign in with `/mcp`).
REST mode calls API v3 directly.

## Qase (test cases)

```bash
req2test publish runs/<timestamp> --to qase --apply            # MCP mode (default)
req2test publish runs/<timestamp> --to qase --qase-mode rest --apply
```

Cases carry steps, expected result and requirement tags. MCP mode needs a Qase MCP server registered for `claude`.

## Dry run and a safe first check

`publish` without `--apply` only prints the items. A careful first live check:

1. Create a throwaway test project (`DEMO` in Qase, `PROJ` in Jira) and a token limited to it.
2. Run `req2test run examples/requirements.md --provider fake`, then `req2test publish <run dir>` and read the dry-run list.
3. Publish one target with `--apply`, look at the result in the tool, delete it, then try the other target.
4. Only then point the settings at a real project.
