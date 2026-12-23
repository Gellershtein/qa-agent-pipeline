"""qa-agent-pipeline: requirements -> tests via a gated multi-agent pipeline.

The package turns a requirements text into review, tasks, a test model, autotests and a report. Each step is a
prompt-defined agent whose answer must pass a deterministic gate before the next step sees it. Entry points are
`cli.main` (the `qa-agent-pipeline` command) and `pipeline.run_pipeline`.
"""

__version__ = "0.1.0"
