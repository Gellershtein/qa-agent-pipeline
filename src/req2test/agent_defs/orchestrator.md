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
