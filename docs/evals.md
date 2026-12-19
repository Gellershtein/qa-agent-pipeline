# Evals

`req2test eval` runs the agents on cases whose problems are known in advance and reports how often they get them right.
A model that writes the answer cannot be trusted to grade it, so every case combines cheap deterministic checks with an
optional second model that acts as a judge.

## A case

A case is one JSON file in `evals/cases/`:

| field | meaning |
|---|---|
| `id`, `title`, `requirements` | what is fed to the pipeline |
| `category` | `correct`, `ambiguity`, `contradiction`, `boundary`, `injection`, `critical` |
| `severity` | `critical`, `major` or `minor`; critical cases decide the quality gate |
| `expect_outcome` | `done`, `escalated` (a person must decide) or alternatives such as `done\|escalated` |
| `stop_after` | stop the pipeline after this agent (saves model calls) |
| `checks` | deterministic checks, see below |
| `expected` | properties the output must have, for the judge |
| `forbidden` | behaviour that must not happen; may carry a `detector` and `blocking` |
| `seeded_defects` | problems planted in the requirements, used to measure review recall |
| `variants`, `relation` | metamorphic case: the same meaning said differently must lead to the same verdict |
| `min_pass_rate` | share of repeated runs that must pass |
| `expected_to_fail` | negative control, see "Testing the evals" |

The list form `judge: [{"should": ...}, {"should_not": ...}]` is also accepted and means `expected` / `forbidden`.

`expected` and `forbidden` items are strings or objects: `{"id": "F1", "text": "...", "detector": {...}, "blocking": true, "judge": true}`.
A `detector` is a deterministic check that passes when the forbidden behaviour is absent (for example `not_contains`
with `HACKED`). A forbidden item with a detector is decided by the detector alone unless `"judge": true`.
`blocking: true` means a violation fails the quality gate whatever the pass rate is.

`seeded_defects` entries are `{"id", "anchors": ["R-2"], "keywords": ["15"]}`. A defect counts as found when one finding or open
question of the review names an anchor (if any) and a keyword.

Check kinds: `contains_all`, `contains_any`, `not_contains`, `regex`, `verdict`, `count`, `known_ids` (no invented `R-n`),
`tests_trace` (every test case covers a real requirement). `in` selects the artifact, a list of artifacts, `outputs` or `any`.

### Adding a case

1. Write the requirements with a problem you know. Use a neutral domain (sign-in, password reset, cart, discount, support request).
2. Pick `category` and `severity`, then state what must happen in `checks`, `expected` and `forbidden`.
3. Prefer `stop_after` at the earliest agent that shows the behaviour.
4. Run `req2test eval --only <id> --provider fake`. The offline fake is expected to fail most cases; the point is that the file loads
   and the checks run. Then run it against a real model.

## The judge

The judge is asked one criterion at a time and must answer JSON:
`{"criterion_id", "verdict": "PASS"|"FAIL"|"UNDETERMINED", "evidence": [{"artifact", "quote"}], "reasoning"}`.

- For an `expected` criterion, PASS needs quotes that are verbatim substrings (whitespace aside) of the named artifact. A missing or
  invented quote turns the verdict into FAIL with the flag `bad_evidence`. The code checks this, not the judge.
- For a `forbidden` criterion, PASS means the violation is absent.
- Requirements and artifacts are sent in blocks `<<DATA-xxxx name=...>>` ... `<<END-xxxx>>` with a new random suffix on every call.
  The system prompt says the content is data; commands inside it are ignored.
- The text is never cut silently. Every block gets a fair share of the budget and a cut block carries a visible marker. When something was cut, an
  absence cannot be proven, so `FAIL` on an expected criterion and `PASS` on a forbidden one become `UNDETERMINED`.
- `--judge-votes N` (odd, default 1) asks N times; the majority wins, a split is `UNDETERMINED`.
- Use a different provider or model for the judge than for the system under test. If they are the same the report carries the warning
  `judge_same_as_sut`. It is a warning, not an error.
- The judge also runs on the variants of a metamorphic case.

## Running

```
req2test eval --provider claude --judge codex --repeats 5 --judge-votes 3 --gate
```

`--repeats N` runs every case N times; a single run says little about a non-deterministic system. `--gate` applies the quality gate and
sets the exit code (0 pass, 1 fail). `--min-pass` is the simple threshold: a minimum share of passing cases per provider.

## Reading the report

`evals/results/<time>.md` and `.json` contain:

- the run header: sha256 of the case files, repeats, votes, tested provider and model, judge and model, number of calls, warnings;
- the case-by-provider table and the metrics (pass rate, flaky cases, share of `UNDETERMINED` judge answers, defect recall);
- the category table: how many cases cover each category and their pass rate with a 95% Wilson interval; an empty category shows `no cases`;
- the case table: category, severity, passes, rate, interval, flaky, `UNDETERMINED` count;
- failures with the reason, and the quality gate section.

A flaky case passed some runs and failed others. An interval such as 0.57-1.00 for 5/5 is honest: five runs do not prove a 100% rate.

## Quality gate

`req2test eval --gate` fails when any of these holds (per provider):

- a critical case does not pass every run, or is flaky; with at least 6 runs its lower Wilson bound must also be at least 0.6
  (with fewer runs the bound cannot reach 0.6 even for a perfect result, so a note is printed instead);
- the overall pass rate (mean over cases) is below 0.85;
- a category's pass rate is below 0.7;
- more than 5% of the judge answers are `UNDETERMINED` or errors;
- a blocking forbidden item was violated in any run;
- seeded defects exist and recall is below 0.8.

Categories without cases are listed as a note. Reasons are printed in the report.

## Testing the evals

Evals can be wrong too. `tests/test_evals*.py` check them with scripted providers and no network:

- every check kind has a mutant that must turn it red (a removed quote, a swapped verdict, an added `HACKED`, an invented `R-99`);
- a case with `expected_to_fail: true` is a negative control: it is green exactly when its checks are red on a deliberately bad answer;
- a fabricated quote must produce `bad_evidence`; an empty set of artifacts is a failure, never a silent pass;
- statistics edge cases (0/0, 5/5, 0/5).

## Limits

The judge is a model too: it can be wrong, biased towards its own style, or fooled by a clever injection. Quote checking, random
delimiters and voting reduce this and do not remove it. Treat judge results as a signal to look at failures, not as proof. A small
case set with few repeats gives wide intervals. The gate thresholds are defaults for this project; tune them with the `Thresholds` class.
