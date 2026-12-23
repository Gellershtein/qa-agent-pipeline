🛤 How a run goes

1. Preparation. Personal data and secrets are replaced with placeholders, and the text is scanned for attempts to steer the model.
2. Intake (in this bot). Two short questions to the model: are these software requirements at all? Does any line try to influence the review?
3. Requirements review. Findings with a severity, questions and a verdict. With a blocker the run stops and the questions go to a person.
4. Tasks for the findings.
5. Test model: test cases with steps, expected results and a coverage map.
6. Autotests for pytest. What the requirements do not say is not invented; it goes to a separate list.
7. Autotests review by a second agent.
8. Report. Its numbers are counted by the program, not by the model.

Every agent sees the requirements and the answers of the earlier ones. All files are in the folder of the run, and run.json holds the state and the checksums of the files.

In the chat a run can go in one piece or step by step: repeat a step, go on, cancel.
