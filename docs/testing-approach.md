# Testing approach

The agents are tested following the ISTQB syllabi for AI-based systems and generative AI
(*Certified Tester AI Testing* and *Testing with Generative AI*). Details of the eval machinery are in [evals](evals.md).

| Principle | Where it is in this project |
|---|---|
| Non-determinism needs a statistical approach | repeated runs, pass-rate thresholds, flaky cases, confidence interval |
| The test oracle problem: no exact expected output | verdict and property checks, metamorphic relations, a model judge as a proxy oracle |
| Hallucinations and reasoning errors in generated testware | invented-id and traceability checks, one gate per step, autotests that are parsed and never run |
| Semi-autonomous operation for critical actions | publishing is a dry run until `--apply`; an unclear review stops for a person |
| Red teaming and prompt injection | hidden-instruction and prompt-leak cases; text from documents is always passed as data |
| Data privacy and security | personal data and secrets masked before any model call; publishing tools limited to create operations |
| Reduce variability | pinned model, isolated CLI calls |
