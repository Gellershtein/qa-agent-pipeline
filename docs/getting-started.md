# Getting started

A walk from zero to a first real result. Every step says what you should see; if you do not see it, run `qa-agent-pipeline doctor`.

## 0. What you need

- Python 3.10 or newer.
- Nothing else for the first run. A model (Claude Code, Codex or a local server) is needed only from step 4.

## 1. Install

```bash
git clone <this repository> && cd qa-agent-pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
qa-agent-pipeline --help
```

## 2. Check the setup

```bash
qa-agent-pipeline doctor
```

It lists Python, the model backends it can find, and the connectors that are configured. `[ok]` is ready, `[warn]` is optional or
not set yet, `[FAIL]` has to be fixed. It sends nothing and calls no model.

## 3. First run without a model

```bash
qa-agent-pipeline run examples/requirements.md --provider fake --out runs
```

You should see `Done. Artifacts in runs/<timestamp>`. Open the folder:

| File | What it is |
|---|---|
| `requirements.md` | the input after masking and numbering (`R-1`, `R-2`, ...) |
| `review.md` | findings (`F-n`, severity, which requirement), open questions (`Q-n`), verdict |
| `tasks.md` | tracker tasks for the findings and questions |
| `test-model.md` | test model and cases (`TC-n`) with a coverage map |
| `autotests/`, `autotests.md` | pytest tests; a run only parses them, `run-tests` executes them |
| `autotests/MISSING.md` | what the tests lacked and could not take from the requirements (see below) |
| `autotests-review.md` | a check of the tests against the cases |
| `report.md` | the summary of the run |
| `pii-report.json` | how many items were masked, per kind (counts only) |
| `injection-report.json` | text that looks like an instruction to an agent (usually empty) |
| `run.json` | where the run was started (`cli` or `telegram`, also the end of the folder name), status, reason, provider, a SHA-256 of every artifact and the injection summary |

The fake provider returns canned text, so this shows the mechanics, not model quality.

## 4. Connect a real model

Pick one. All of them behave the same from here on.

```bash
qa-agent-pipeline run examples/requirements.md --provider claude     # Claude Code CLI, signed in
qa-agent-pipeline run examples/requirements.md --provider codex      # Codex CLI, signed in
R2T_OPENAI_BASE_URL=http://localhost:11434/v1 R2T_OPENAI_MODEL=<model> \
  qa-agent-pipeline run examples/requirements.md --provider openai-compatible   # Ollama, LM Studio, vLLM
```

To keep the settings, create a local file once and fill it in (only you can read it, and it is never committed):

```bash
qa-agent-pipeline init        # .env from .env.example
qa-agent-pipeline doctor
```

Exit codes: `0` done, `1` error, `2` stopped for a person (the review asked for clarification, found a `[blocker]`, or a gate failed twice).
Exit code 2 is a normal outcome, not a crash: read `review.md` and fix the requirements.

## 5. Your own requirements

```bash
qa-agent-pipeline run my-requirements.md --provider claude
qa-agent-pipeline run confluence:<page id or URL> --provider claude      # needs the Atlassian settings, see docs/connectors.md
```

Personal data and secrets are masked before the model sees the text. Text that looks like an instruction to the agent is flagged
in `injection-report.json` and treated as data.

## 6. Publish to Jira and Qase

Publishing is a dry run until you say `--apply`.

```bash
JIRA_PROJECT=PROJ QASE_PROJECT=DEMO qa-agent-pipeline publish runs/<timestamp>   # lists what would be created, sends nothing
qa-agent-pipeline publish runs/<timestamp> --apply                        # creates Jira tasks, then Qase cases
qa-agent-pipeline run my-requirements.md --publish --apply                # the same in one command, after a clean run
```

The two project keys are required even for the dry run; any invented ones do there. For `--apply` put the real ones into `.env`.
Use a test Jira project and a test Qase project first. The result of each target is kept in `published.json` in the run folder;
a second `--apply` on the same run is refused unless you add `--again`. Setup of the two systems: [connectors.md](connectors.md).

## 7. Measure the agents

```bash
qa-agent-pipeline eval --provider fake --judge none                       # the machinery, offline
qa-agent-pipeline eval --provider claude --repeats 5 --gate --out evals/results
```

The judge comes from `R2T_JUDGE` and `R2T_JUDGE_MODEL` in `.env` (`init` sets them). It must be another model than the tested one, otherwise
the gate fails. The report has a pass rate with a confidence interval per category and the failures with the evidence. [evals.md](evals.md).

## 8. Other ways to use it

- Inside Claude Code: `qa-agent-pipeline export --out my-project` writes the agents and skills as subagents ([runtimes.md](runtimes.md)).
- From a phone or a chat: `qa-agent-pipeline bot` ([telegram-bot.md](telegram-bot.md)).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `error: claude ...` or a timeout | the CLI is not signed in or not on `PATH`; run `claude` once by hand, then `qa-agent-pipeline doctor` |
| exit code 2 on every run | the model keeps breaking the output format; try a stronger model or look at the last gate message in the run folder |
| `publish` says the run was changed | an artifact differs from `run.json`; run the pipeline again instead of editing files |
| `already published ... use --again` | the receipt in `published.json` says every chosen target finished; use `--again` only if you want duplicates |
| Qase or Jira step fails half-way | the message lists what was created; fix the cause and run `publish` again, the finished target is skipped. An agent (MCP) write that stopped half-way is refused until you check the project and add `--to qase --again` (or `--to jira --again`) |

## What `autotests/MISSING.md` means

The requirements rarely contain everything a test needs: test users and their passwords, selectors,
endpoints, test data. The autotests agent is told not to make them up. A test reads such a value with
`app.setting("<name>")` (`qa-agent-pipeline run-tests` provides `app` and takes the values from `--setting` or the environment), and skips itself with `missing input: <name>` while the value is empty. Every gap is listed in the
`## Missing inputs` section of `autotests.md`; the answer is rejected and retried once if that section is absent or
malformed. The pipeline turns the section into `autotests/MISSING.md`: a table of what to provide and which test cases
(`TC-n`) depend on it. `report.md` ends with a `## Missing inputs` block that gives the count and points to the file, the
`qa-agent-pipeline run` output prints the same count, and the Telegram bot adds the file to `autotests.zip`.

When nothing is missing the file still exists and says "nothing missing", so the link in the report always works.

## Running the generated tests (optional)

`qa-agent-pipeline run` does not run the tests; the Telegram bot does it only on the sites its owner allowed. To execute them yourself in a throwaway Docker container:

```bash
qa-agent-pipeline run-tests runs/<timestamp> --build          # --build only the first time: builds a small image with pytest (needs network once)
qa-agent-pipeline run-tests runs/<timestamp> --setting discount_code=TEST10
R2T_SETTING_PASSWORD=... qa-agent-pipeline run-tests runs/<timestamp> --url https://shop.example.com/     # in a browser on the tested site
```

With `--url` the steps of the tests (`app.goto`, `app.fill`, `app.click` and the others listed in the `test-automation` skill) are done by a fresh
Chrome on your computer. The test code stays in the container without a network and only sends the names of these actions; the browser can
reach only the host of the address and has none of your sign-ins. Each test starts in an empty session. `test-run/` gets a picture of the last page of
every test. Values for `app.setting(...)` come from `--setting name=value` or from `R2T_SETTING_<NAME>`. Needs `pip install '.[browser]'` and Google Chrome.
Use a test environment: the tests really click and submit forms.

Without `--url` a test cannot reach a real system; the run checks only the skeleton. The result goes to `test-run.md` and `test-run.json`
in the run folder: `passed`, `failed`, `blocked` (a step could not be done: no such element, or the page did not load), `draft` (the test calls a helper the agent only sketched), `missing-input` (a value from
`MISSING.md` was not supplied). Exit code `1` when a test failed, errored or was blocked, the run timed out, or the tests did not run to the end. `--timeout` sets the limit in seconds, `--docker` the Docker program. Needs Docker.

An honest caveat: a failed test is a lead, not yet a defect. The test was written by a model, so read it and look at its picture first. A skipped test
proves nothing, and a green run says only what the assertions check.