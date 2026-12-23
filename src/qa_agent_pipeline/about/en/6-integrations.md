🔌 Confluence, Jira and Qase

• Confluence: the requirements can come straight from a page.
• Jira: the findings of the review become tasks.
• Qase: the test cases go to a separate suite of the run, with steps, priority, type and tags.

Two ways to connect
MCP: a separate agent publishes, and it is only allowed to create. REST: ordinary API requests without a model.

How publishing is protected
• Without an explicit permission only a list of what would be created is shown.
• A run with a blocker, or with files changed after the check, cannot be published.
• What was created is written to a receipt, so a second start does not create copies.
• After publishing, pictures of the lists and of the single items are taken.
• One command deletes what this run created. It does not touch anything else.
