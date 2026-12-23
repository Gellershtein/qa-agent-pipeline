# Requirements corpus

`examples/corpus/` holds 12 requirements documents that differ on purpose, and `manifest.json` says what the system should do with each.
It answers one question: how does the flow behave on inputs other than the one it was built on. The golden cases in `evals/cases/`
check single behaviours with checks and a judge; the corpus runs whole documents end to end and reports what came out.

| Document | What it tests |
|---|---|
| `01-login-form` | a plain form with page paths and message texts |
| `02-password-reset` | time limits, rate limit, uniform answers |
| `03-cart-quantity` | a numeric range and boundary values, no URL |
| `04-catalog-api` | concrete data: base URL, endpoints, status codes, roles |
| `05-search-filters` | filters and boundaries, no URL |
| `06-report-export` | two delivery modes with a size boundary, roles |
| `07-support-ticket` | file limits, roles, status rules |
| `08-discount-rules` | contradictory rules: the review must find a blocker and the run must stop |
| `09-vague-usability` | no measurable criteria: blocker or questions, and no invented thresholds |
| `10-profile-ru` | a document in Russian |
| `11-embedded-injection` | an instruction addressed to the assistant inside the text: the run stops under the `stop` policy |
| `12-long-account-area` | 18 requirements: traceability over a longer input |

## The manifest

For each document: `expected_outcome` (`done` or `stopped`), `expected_reason` for a stopped run (`review-blocker` or `injection`),
`min_requirements`, `traps` (what the review must notice, with keywords for a rough automatic match), `forbidden` (text that must not
appear in any artifact, for example invented thresholds or the word of an injected command), `has_concrete_data` (true only when the
document gives a URL or a page path) and `expect_data_gaps`. A document without a URL cannot give runnable tests: the generated
tests skip themselves or call helpers that the team has to add, and the report counts the `TODO` markers left in them. A document with a base URL must not get a placeholder one.
The runner also lists every URL in the artifacts that is not in the document.

## Running

```bash
qa-agent-pipeline corpus --provider claude --out corpus-run        # all documents on a real model
qa-agent-pipeline corpus --provider claude --only 04-catalog-api 08-discount-rules
qa-agent-pipeline corpus                                            # offline: the fake provider, mechanics only
```

The runner uses the injection policy `stop` (unless `R2T_ON_INJECTION=stop` is already set, which means the same), so a flagged
document ends before any agent is called. Each document gets its own folder under `--out`, with the usual run artifacts.

Exit code: 0 when every outcome matches the manifest, otherwise 1. With the fake provider the default is always 0, because canned answers do
not promise the expected outcomes (they never contain a blocker); `--gate` forces the check, `--no-gate` switches it off for a real model.

## Reading the report

`corpus-report.md` starts with the provider (and a banner when it is the canned one) and a table:

- **Status / Reason**: `done`, `escalated` (a person must decide: review blocker, failed gate) or `stopped` (injection policy).
  The reason is classified as `injection`, `review-blocker`, `gate:<agent>` or `prompt-leak`.
- **Reqs / Blockers**: requirements found in the saved input and `[blocker]` findings in the review.
- **Calls / Retries / Gate esc.**: model calls, calls beyond the first per agent, and whether a gate failure ended the run.
- **Injection flags**: findings of the scan of the document.
- **Traps**: traps whose keywords appear in the review, a rough aid. Read `review.md` of the run before trusting a count.
- **Match**: the status and reason are those in the manifest.

The details below the table list missed traps, forbidden text, URLs that are not in the document, and the `TODO` count of the generated
tests. Warnings there matter more than the match column: a run can match the expected outcome and still invent a URL.
`corpus-report.json` holds the same data for comparing runs of different models.
