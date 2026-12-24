📏 How quality is measured

A model answers a little differently every time, so one good run proves little.

• 48 cases with a known answer: clean requirements, contradictions, vague words, boundary values, injected instructions, personal data.
• Every case is repeated several times, and the result comes with a confidence interval.
• Code does the main checks. The meaning of an answer is judged by a model that has to give a quote.
• 12 documents of different kinds are run separately, and the outcome is compared with the expected one.

The latest result
137 of 144 exams passed, 95 %. All contradictions and injected instructions were recognised. The weak spot: the reviewer sometimes raises a needless blocker on good requirements.

What it is for
After a change of a prompt or of the model it is clear at once whether things got better or worse.

The code of the project has ordinary tests, about a thousand. They need no network and no model and run on every change.
