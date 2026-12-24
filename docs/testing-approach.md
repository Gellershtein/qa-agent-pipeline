# Testing approach

The agents are tested following the ISTQB syllabi for AI-based systems and generative AI
(*Certified Tester AI Testing* and *Testing with Generative AI*). Details of the eval machinery are in [evals](evals.md).

| Principle | Where it is in this project |
|---|---|
| Non-determinism needs a statistical approach | repeated runs, pass-rate thresholds, flaky cases, confidence interval |
| The test oracle problem: no exact expected output | verdict and property checks, metamorphic relations, a model judge as a proxy oracle |
| Hallucinations and reasoning errors in generated testware | invented-id and traceability checks, one gate per step, autotests that are parsed and not run during the pipeline |
| Semi-autonomous operation for critical actions | publishing is a dry run until `--apply`; an unclear review stops for a person |
| Red teaming and prompt injection | hidden-instruction and prompt-leak cases; text from documents is always passed as data |
| Data privacy and security | personal data and secrets masked before any model call; publishing tools limited to create operations |
| Reduce variability | pinned model, isolated CLI calls |

## How the test cases are designed

The test design agent works with the vocabulary of the ISTQB Foundation Level syllabus. It chooses a technique by the shape of a requirement
and classifies every case; the gate refuses a case without these values, and they are published with the case.

| Field | Values | How it is chosen |
|---|---|---|
| Technique | equivalence partitioning, boundary value analysis, decision table, state transition, use case, error guessing | values treated alike, a limit, several conditions together, statuses, a whole scenario, a typical mistake |
| Level | component, integration, system, acceptance | the lowest level where the defect can be found |
| Type | functional, security, usability, performance | functional, unless a requirement asks for another quality |
| Priority | high, medium, low | risk: damage multiplied by likelihood |

The code checks that the values are allowed and counts the cases by priority, level and technique for the report. Whether the choice is a good one
is not checked by code: a person reads the test model before it is published.
