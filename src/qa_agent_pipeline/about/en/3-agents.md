🤖 Agents and the orchestrator

Six agents, each with its own work:
• Requirements review: looks for ambiguity, contradictions and gaps, gives the verdict.
• Tasks: turns findings and questions into tasks.
• Test design: writes the test model and the test cases.
• Autotests: writes the code of the tests.
• Autotests review: compares the code with the cases.
• Report: sums up.

What an agent consists of
A role file (who it is and what it may do) and a skill (the way of working, the format of the answer, the limits, the signs that it is done). The behaviour of an agent can be changed without touching the code.

An agent cannot do the work of another one: if the review suddenly writes test cases, its answer is refused.

The orchestrator
It is ordinary code. It sets the order, checks the answers, asks once for a correction and stops the run. Code cannot be talked into skipping a check.
An AI orchestrator can be added to it. It reads every answer, compares it with the requirements and decides: accept, return once for a correction or stop the run. A remark counts only with an exact quote, and it cannot lift the checks of the code.

The agents and skills can also be exported to Claude Code, where a model calls the others itself.
