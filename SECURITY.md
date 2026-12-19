# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private vulnerability reporting
(Security tab, "Report a vulnerability") and include the version, steps to reproduce and the impact.
You can expect a first answer within a week.

## Scope

In scope: leaking personal data or secrets past the masking step, a way to make the pipeline run generated code,
publishing without `--apply`, and credentials written to logs or run folders.

Out of scope: the quality of a model's answers, and the fact that masking is heuristic (see `docs/security.md`).

## Handling credentials

Never commit `.env` or run folders. Use tokens with the minimum rights and rotate any token that was shown in a log or a chat.
