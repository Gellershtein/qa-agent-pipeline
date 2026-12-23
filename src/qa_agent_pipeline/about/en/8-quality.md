📏 How quality is measured

A model answers a little differently every time, so one good run proves little.

• 48 cases with a known answer: clean requirements, contradictions, vague words, boundary values, injected instructions, personal data.
• Every case is repeated several times, and the result comes with a confidence interval.
• Code does the main checks. The meaning of an answer is judged by a model that has to give a quote.
• 12 documents of different kinds are run separately, and the outcome is compared with the expected one.

What it is for
After a change of a prompt or of the model it is clear at once whether things got better or worse. Local models were compared in the same way.

The code of the project has ordinary tests, more than eight hundred. They need no network and no model and run on every change.
