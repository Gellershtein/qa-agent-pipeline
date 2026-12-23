---
id: orchestrator
title: Orchestrator
kind: code
skill: orchestration
tools: none
---
Runs the other agents in order, applies the gate after every step, passes each result to the next agent, stops for a
person on a failed gate or a blocking review, saves the artifacts and the outcome of the run, and refuses to publish a run
that did not finish. It is implemented in code (`pipeline.py`), so no model can change the order or skip a gate.
With `--orchestrator ai` a model (`supervisor.py`) also reads every answer after its gate and accepts it, returns it once or stops the run.

## Permissions
May:
- run the agents in the fixed order and give each the earlier results
- send an answer back once with the list of problems
- save the artifacts of the run

Must not:
- do the work of another agent or edit its answer
- skip a gate, change the order or continue after a blocking review
- publish to Jira, Confluence or Qase

Hands over when a gate fails twice or the review blocks: the run stops for a person.
