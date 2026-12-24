# Contributing

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -q          # offline: fake provider and fake HTTP transport
ruff check .
qa-agent-pipeline doctor    # what is set up on this machine; sends nothing
qa-agent-pipeline init      # optional: a local .env from .env.example
```

CI (`.github/workflows/ci.yml`) runs `pytest -q` on Python 3.10 and 3.13, `ruff check .`, the fake-provider evals
(`qa-agent-pipeline eval --provider fake --judge none`, which only shows that the machinery works) and a gitleaks scan of the whole history.
A change is ready when the same four checks pass locally.

## Rules of the repository

- One commit does one thing and leaves the tests green; a behaviour change comes with a test in the same commit.
- Commit messages follow Conventional Commits (`feat(scope): ...`, `fix`, `test`, `docs`, `chore`); the body says why.
- Examples and test data use a neutral domain (sign-in, password reset, cart, quantity, discount), invented names and `example.com`.
- Secrets never go in: configuration comes from the environment or a local `.env`; run folders stay out of git.

## Release checklist (before the repository goes public)

1. **Secrets**: `gitleaks detect` over the whole history is clean; `.env` and `runs/` are not tracked (`git ls-files | grep -E '\.env|runs/'` is empty); every token that was ever pasted into a chat or log is rotated.
2. **License**: `LICENSE` matches the `license` field in `pyproject.toml` and the License section of the README.
3. **History**: `git log -p` has no personal paths, personal addresses or tokens; commit authors are the noreply address; the history is short and readable.
4. **README and docs**: the Quick start and the commands in `docs/getting-started.md` work in a clean folder on the fake provider
   (`doctor`, `init`, `run`, `publish` as a dry run, `export`); links resolve; the options and environment variables in the docs match
   `qa-agent-pipeline <command> --help` and `.env.example`.
5. **Examples**: `examples/` uses invented data only; `examples/sample-run/` is regenerated from a fresh `qa-agent-pipeline run examples/requirements.md --provider fake`
   (every file of a fresh run is present, including `injection-report.json`, and `run.json` has the same fields), and its README says it is a fake-provider run.
6. **Forbidden-word scan**: the working folder and `git log -p` contain none of the words and names the project keeps out
   (the list is in your local, untracked notes); test data uses neutral examples and synthetic tokens.
7. **.gitignore**: `.env*` (except `.env.example`), `runs/`, `artifacts/`, caches, virtual environments and local agent state are listed.
8. **CI**: tests, lint, fake evals and the secret scan are green on the default branch.
9. **Tests**: `pytest -q` passes on the minimum and the latest supported Python.
