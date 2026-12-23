🚦 Quality gates

After every agent, code checks the answer:
• are all required sections there, and none that belongs to another agent;
• do findings, cases and links to requirements have the right shape;
• does the coverage map agree with the cases;
• can the code of the autotests be parsed, and is there nothing forbidden in it.

If something is wrong, the agent gets the list of problems and one attempt to correct them. If that fails, the run stops and a person decides.

When a run stops by itself
• The requirements have a blocker: without an answer the tests cannot be designed.
• An answer failed the check twice.
• The text tries to steer the model.

False blockers
For every blocker there is one more question: do the requirements already contain the answer? A blocker is lowered only when the model gives a quote and the code finds it in the text. The change is visible in the review file.
