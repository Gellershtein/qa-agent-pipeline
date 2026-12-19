# Contributing

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest -q          # offline: fake provider and fake HTTP transport
ruff check .
```

## Rules of the repository

- One commit does one thing and leaves the tests green; a behaviour change comes with a test in the same commit.
- Commit messages follow Conventional Commits (`feat(scope): ...`, `fix`, `test`, `docs`, `chore`); the body says why.
- Examples and test data use a neutral domain (sign-in, password reset, cart, quantity, discount), invented names and `example.com`.
- Secrets never go in: configuration comes from the environment or a local `.env`; run folders stay out of git.

## Release checklist (before the repository goes public)

1. **Secrets**: `gitleaks detect` over the whole history is clean; `.env` and `runs/` are not tracked (`git ls-files | grep -E '\.env|runs/'` is empty); every token that was ever pasted into a chat or log is rotated.
2. **License**: `LICENSE` matches the `license` field in `pyproject.toml` and the License section of the README.
3. **History**: `git log -p` has no personal paths, personal addresses or tokens; commit authors are the noreply address; the history is short and readable.
4. **README**: Quick start commands work in a clean folder on the fake provider; the table in "How to check it works" matches the real output; links resolve.
5. **Examples**: `examples/` uses invented data only; `examples/sample-run/` is a real run and is marked as a fake-provider run.
6. **.gitignore**: `.env*` (except `.env.example`), `runs/`, `artifacts/`, caches, virtual environments and local agent state are listed.
7. **CI**: tests, lint, fake evals and the secret scan are green on the default branch.
8. **Tests**: `pytest -q` passes on the minimum and the latest supported Python.
