"""Command line entry point (`qa-agent-pipeline ...`): parses arguments and calls the pipeline, publish, eval, corpus, doctor, export and bot code.

It holds no flow logic of its own. Exit codes: 0 ok, 1 error or usage mistake, 2 the run stopped for a human decision.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from .config import Settings, load_dotenv
from .connectors import ApiError, ConfigError, ConfluenceSource, FileSource
from .export import TARGETS as EXPORT_TARGETS
from .export import export
from .gates import HumanEscalation
from .injection import POLICIES, normalize_text, policy_from_env
from .pipeline import RunControl, run_pipeline
from .agents import AgentSpec
from .cleanup import cleanup_run
from .publish import MODES, TARGETS, publish_run
from .providers import PROVIDER_NAMES, LLMProvider, ProviderError, get_provider
from .supervisor import MODES as ORCHESTRATORS
from .supervisor import Decision
from .supervisor import mode_from_env as orchestrator_from_env


class _Parser(argparse.ArgumentParser):
    """A usage error exits with 1: exit code 2 is reserved for "stopped for a human decision"."""

    def error(self, message: str):  # type: ignore[override]
        """Print the usage and the message, then exit with 1 instead of argparse's 2."""
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


# expected failures reported as `error: ...` with exit code 1, without a traceback
_ERRORS = (ProviderError, ApiError, ConfigError, ValueError, OSError)


def _judge_provider(name: str | None, model: str | None) -> LLMProvider | None:
    """Build the eval judge, or None when no judge is set.

    `name` and `model` are the flags; without them `R2T_JUDGE` and `R2T_JUDGE_MODEL` decide. `R2T_JUDGE_MODEL` belongs to
    `R2T_JUDGE`, so it is ignored when the flag names the judge. The model applies to the judge only, not to the tested provider."""
    settings = Settings.from_env()
    if name is None:
        name, model = settings.judge or "none", model or settings.judge_model
    if name == "none":
        return None
    if not model:
        return get_provider(name)
    if name not in ("claude", "openai-compatible"):
        raise ValueError(f"a judge model can be set for a claude or openai-compatible judge, not for {name}")
    return get_provider(name, replace(settings, claude_model=model, openai_model=model))


def main(argv: list[str] | None = None) -> int:
    """Parse `argv`, run the chosen sub-command and return the process exit code (see the note at the top)."""
    p = _Parser(prog="qa-agent-pipeline", description="Requirements to a reviewed test plan with quality gates: review, tasks, test model, autotests, report.")
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run the pipeline on a requirements file")
    run.add_argument("source", nargs="?", help="requirements file, or confluence:<page id or URL>")
    run.add_argument("--provider", choices=PROVIDER_NAMES, help="default: R2T_PROVIDER or claude")
    run.add_argument("--on-injection", choices=POLICIES, help="flag: only report injection findings; stop: end the run on a high or critical one; strict: on a medium one too (default: R2T_ON_INJECTION or flag)")
    run.add_argument("--orchestrator", choices=ORCHESTRATORS,
                     help="code: the program checks the form of every answer; ai: a model also checks the content and may return an answer once or stop the run (default: R2T_ORCHESTRATOR or code)")
    run.add_argument("--out", default="runs", help="output directory (default: runs)")
    run.add_argument("--language", choices=("ru", "en"), default="", help="language of the artifacts (default: the language of the requirements)")
    run.add_argument("--keep-pii", action="store_true", help="do not mask personal data and secrets before sending to the model")
    run.add_argument("--publish", nargs="*", metavar="TARGET",
                     help="after a clean run, publish to jira and/or qase (no target = both): Jira first, then Qase; a dry run unless --apply")
    run.add_argument("--apply", action="store_true", help="with --publish: really create issues/cases")
    run.add_argument("--jira-mode", choices=MODES, default="mcp", help="with --publish: mcp (an agent with Atlassian MCP tools) or rest")
    run.add_argument("--qase-mode", choices=MODES, default="mcp", help="with --publish: mcp (an agent with Qase MCP tools) or rest")

    sub.add_parser("providers", help="list available model providers")

    ev = sub.add_parser("eval", help="score the agents on known cases (deterministic checks, optional model judge)")
    ev.add_argument("--cases", default="evals/cases", help="folder with *.json cases (default: evals/cases)")
    ev.add_argument("--provider", nargs="+", choices=PROVIDER_NAMES, default=["claude"], help="providers to compare")
    ev.add_argument("--judge", choices=[*PROVIDER_NAMES, "none"], help="provider used as judge (default: R2T_JUDGE or none)")
    chosen = ev.add_mutually_exclusive_group()
    chosen.add_argument("--only", nargs="+", help="run only these case ids")
    chosen.add_argument("--core", action="store_true", help="run only the core set listed in evals/core.txt")
    ev.add_argument("--out", default="evals/results", help="where to save the JSON and Markdown report")
    ev.add_argument("--repeats", type=int, default=1, help="run every case N times: one run proves little for a non-deterministic system")
    ev.add_argument("--judge-model", help="model of a claude or openai-compatible judge (default: R2T_JUDGE_MODEL or the provider's usual model)")
    ev.add_argument("--judge-votes", type=int, default=1, help="ask the judge N times per criterion (odd) and take the majority")
    ev.add_argument("--gate", action="store_true", help="apply the quality gate to every provider; exit 1 if it fails")
    ev.add_argument("--strict", action="store_true", help="with --gate: warnings (too few runs, empty categories, self-judge) fail the gate")
    ev.add_argument("--allow-self-judge", action="store_true", help="with --gate: accept a judge that is the same provider and model as the tested one")
    ev.add_argument("--keep", metavar="DIR", help="keep every run's raw artifacts under DIR/<provider>/<case id>/")
    ev.add_argument("--min-pass", type=float, default=0.0, help="exit with 1 if a provider's case pass rate is lower")

    co = sub.add_parser("corpus", help="run the requirements corpus (examples/corpus) and compare each outcome with its manifest")
    co.add_argument("--dir", default="examples/corpus", help="corpus folder with the documents and manifest.json")
    co.add_argument("--provider", choices=PROVIDER_NAMES, default="fake", help="default: fake (offline, mechanics only)")
    co.add_argument("--out", default="corpus-run", help="where the runs and corpus-report.md / corpus-report.json go (default: corpus-run)")
    co.add_argument("--only", nargs="+", help="run only these document slugs, for example 04-catalog-api")
    co.add_argument("--gate", action=argparse.BooleanOptionalAction, default=None,
                    help="exit 1 when an outcome differs from the manifest (default: on for a real model, off for fake)")

    rt = sub.add_parser("run-tests", help="execute the generated tests of a finished run in a throwaway Docker container (opt-in)")
    rt.add_argument("run_dir", help="run folder, for example runs/20261220-101500")
    rt.add_argument("--setting", action="append", default=[], metavar="NAME=VALUE", help="value for app.setting(NAME); repeatable")
    rt.add_argument("--url", default="", help="address of the tested site: the steps are done in a browser that can reach only this host")
    rt.add_argument("--timeout", type=int, help="seconds before the container is killed (default: 120, with --url 600)")
    rt.add_argument("--build", action="store_true", help="build the runner image first when it is missing (needs network once)")
    rt.add_argument("--docker", default="docker", help="docker executable (default: docker)")

    bot = sub.add_parser("bot", help="run the Telegram bot (requirements in, artifacts out)")
    bot.add_argument("--provider", choices=PROVIDER_NAMES, help="default: R2T_PROVIDER or claude")

    pub = sub.add_parser("publish", help="publish a finished run to Jira (tasks) and/or Qase (test cases)")
    pub.add_argument("run_dir", help="a runs/<timestamp> folder")
    pub.add_argument("--to", nargs="+", choices=TARGETS, default=list(TARGETS))
    pub.add_argument("--jira-mode", choices=MODES, default="mcp", help="mcp: an agent with Atlassian MCP tools (default); rest: direct API")
    pub.add_argument("--qase-mode", choices=MODES, default="mcp", help="mcp: an agent with Qase MCP tools (default); rest: direct API")
    pub.add_argument("--apply", action="store_true", help="really create issues/cases; without it nothing is sent")
    pub.add_argument("--again", action="store_true", help="publish a target again even though published.json says it finished")

    clean = sub.add_parser("cleanup", help="delete the Jira issues and Qase cases that a run published")
    clean.add_argument("run_dir", help="a runs/<timestamp> folder with published.json")
    clean.add_argument("--from", dest="targets", nargs="+", choices=TARGETS, default=list(TARGETS))
    clean.add_argument("--apply", action="store_true", help="really delete (cannot be undone); without it the items are only listed")

    clean.add_argument("--without-evidence", action="store_true", help="delete even though there are no screenshots of the items")

    evi = sub.add_parser("evidence", help="save screenshots of the Jira issues and Qase cases that a run published")
    evi.add_argument("run_dir", nargs="?", help="a runs/<timestamp> folder with published.json")
    evi.add_argument("--of", dest="targets", nargs="+", choices=TARGETS, default=list(TARGETS))
    evi.add_argument("--sign-in", action="store_true", help="open a Chrome window to sign in once; quit it when you are done")

    sub.add_parser("doctor", help="check the setup (python, models, connectors) and say what to do next; sends nothing")
    sub.add_parser("init", help="create a local .env from .env.example (never overwrites)")

    exp = sub.add_parser("export", help="write the agents and skills as Claude Code subagents and skills")
    exp.add_argument("--target", choices=EXPORT_TARGETS, default="claude")
    exp.add_argument("--out", default=".", help="project folder to write into (default: the current folder)")
    exp.add_argument("--force", action="store_true", help="overwrite files that were not generated by this command")

    args = p.parse_args(argv)
    if args.cmd == "run":
        try:
            _resolve_run_args(args)
        except ValueError as exc:
            p.error(str(exc))
    load_dotenv()
    if args.cmd == "providers":
        print("\n".join(PROVIDER_NAMES))
        return 0

    if args.cmd == "doctor":
        from .doctor import FAIL, render, run_checks

        checks = run_checks()
        print(render(checks))
        return 1 if any(c.status == FAIL for c in checks) else 0

    if args.cmd == "init":
        from .doctor import init_env

        try:
            path = init_env()
        except (FileExistsError, FileNotFoundError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Created {path} (readable by you only). Fill in what you need, then run: qa-agent-pipeline doctor")
        return 0

    if args.cmd == "export":
        try:
            written = export(args.target, args.out, args.force)
        except (FileExistsError, ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print("\n".join(str(path) for path in written))
        if not any(path.name == "settings.json" for path in written):
            print("warning: .claude/settings.json is yours and was not changed, so the agent permissions are NOT in force; "
                  "copy the `permissions` block from docs/runtimes.md", file=sys.stderr)
        print(f"Wrote {len(written)} file(s). They are generated: edit agent_defs/ and skills/, then export again.")
        return 0

    if args.cmd == "eval":
        from .evals import evaluate_gate, load_cases, load_core, markdown, metrics, run_suite, save

        try:
            cases = load_cases(args.cases)
            wanted = load_core(args.cases) if args.core else args.only
            if args.core and not wanted:
                raise ValueError("no core set: core.txt is missing or empty next to the case folder")
            if wanted:
                cases = [c for c in cases if c.id in wanted]
                if not cases:
                    raise ValueError(f"no case matches {wanted}")
            judge = _judge_provider(args.judge, args.judge_model)
            keep = Path(args.keep) if args.keep else None
            by_provider, meta = run_suite(
                cases, {p: get_provider(p) for p in args.provider}, judge, keep, max(1, args.repeats), args.judge_votes, args.cases
            )
        except _ERRORS as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        gates = (
            {
                p: evaluate_gate(
                    rs, strict=args.strict, allow_self_judge=args.allow_self_judge,
                    self_judge="judge_same_as_sut" in meta["providers"][p]["warnings"],
                )
                for p, rs in by_provider.items()
            }
            if args.gate
            else None
        )
        print(markdown(by_provider, meta, gates))
        if "fake" in by_provider:
            print("NOTE: the fake provider is canned; this run checks the mechanics, not model quality.", file=sys.stderr)
        print(f"Saved: {save(by_provider, args.out, meta, gates)}")
        worst = min(metrics(rs)["case_pass_rate"] for rs in by_provider.values())
        gate_failed = gates is not None and not all(g.passed for g in gates.values())
        return 1 if worst < args.min_pass or gate_failed else 0

    if args.cmd == "corpus":
        from .corpus import exit_code, run_corpus

        try:
            data = run_corpus(Path(args.dir), args.provider, Path(args.out), args.only)
        except (*_ERRORS, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print((Path(args.out) / "corpus-report.md").read_text(encoding="utf-8"))
        if data["canned"]:
            print("NOTE: the fake provider is canned; outcomes check the mechanics, not model quality.", file=sys.stderr)
        print(f"Saved: {Path(args.out) / 'corpus-report.md'}, {Path(args.out) / 'corpus-report.json'}")
        return exit_code(data, args.gate)

    if args.cmd == "run-tests":
        from .testrun import exit_code, run_tests, settings_from_env

        try:
            settings = settings_from_env() | dict(item.split("=", 1) for item in args.setting)
            data = run_tests(args.run_dir, settings=settings, url=args.url, timeout=args.timeout or (600 if args.url else 120), build=args.build, docker=args.docker)
        except (*_ERRORS, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print((Path(args.run_dir) / "test-run.md").read_text(encoding="utf-8"))
        print(f"Saved: {Path(args.run_dir) / 'test-run.md'}, {Path(args.run_dir) / 'test-run.json'}")
        return exit_code(data)

    if args.cmd == "bot":
        from .telegram_bot import Bot

        try:
            provider = get_provider(args.provider)
            if provider.name == "codex":
                raise ConfigError("the bot does not run on codex: it can read files of this computer, and the texts come from a chat")
            bot = Bot.from_env(provider)
            name = bot.prepare()
        except (ConfigError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Bot {'@' + name if name else ''} started. Press Ctrl+C to stop.", flush=True)
        try:
            bot.run_forever()
        except KeyboardInterrupt:
            pass
        return 0

    if args.cmd == "publish":
        try:
            done = publish_run(args.run_dir, tuple(args.to), apply=args.apply, jira_mode=args.jira_mode,
                               qase_mode=args.qase_mode, again=args.again)
        except _ERRORS as exc:
            return _publish_failed(exc)
        _print_published(done, args.apply)
        _capture_published(args.run_dir, tuple(done), args.apply)
        return 0

    if args.cmd == "evidence":
        from .evidence import FOLDER, capture, sign_in

        if not args.sign_in and not args.run_dir:
            print("error: name a run folder, or use --sign-in", file=sys.stderr)
            return 1
        try:
            if args.sign_in:
                print("Sign in in the Chrome window, then quit it (Cmd+Q on a Mac). The session stays in a separate profile on this computer.", flush=True)
                sign_in(tuple(args.targets))
            taken = capture(args.run_dir, tuple(args.targets)) if args.run_dir else {}
        except _ERRORS as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for target, keys in taken.items():
            print(f"{target}: {len(keys)} screenshot(s): {', '.join(keys)}")
        if args.run_dir:
            print(f"Saved in {Path(args.run_dir) / FOLDER}" if taken else "Nothing new to capture.")
        return 0

    if args.cmd == "cleanup":
        try:
            found = cleanup_run(args.run_dir, tuple(args.targets), apply=args.apply, need_evidence=not args.without_evidence)
        except _ERRORS as exc:
            print(f"error: {exc}", file=sys.stderr)
            print("What was deleted before the failure is in published.json; repeat the command to continue.", file=sys.stderr)
            return 1
        for target, keys in found.items():
            print(f"{target}: {len(keys)} item(s) {'deleted' if args.apply else 'to delete'}: {', '.join(keys)}")
        if not found:
            print("Nothing to delete.")
        elif not args.apply:
            print("Dry run: nothing was deleted. Add --apply to delete them; this cannot be undone.")
        return 0

    if args.apply and args.publish is None:
        print("error: --apply needs --publish", file=sys.stderr)
        return 1
    try:
        provider = get_provider(args.provider)
        if args.source.startswith("confluence:"):
            requirements = ConfluenceSource.from_env(args.source.removeprefix("confluence:")).load()
        else:
            requirements = FileSource(args.source).load()
        if not normalize_text(requirements).strip():  # a file of invisible characters only, such as a byte-order mark
            raise ConfigError("the requirements are empty")
        result = run_pipeline(requirements, provider, args.out, source="cli", mask=not args.keep_pii,
                              on_injection=args.on_injection or policy_from_env(), language=args.language,
                              orchestrator=args.orchestrator or orchestrator_from_env(), control=_PrintDecisions())
    except HumanEscalation as exc:
        print(f"Stopped for a human decision: {exc}", file=sys.stderr)
        _print_run_dir(exc)
        return 2
    except _ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        _print_run_dir(exc)
        return 1
    if result.pii.total:
        print(f"Masked {result.pii.total} personal-data/secret item(s) before sending: {result.pii.counts}")
    print(f"Done. Artifacts in {result.run_dir}")
    if "autotests" in result.artifacts:
        print(f"Missing inputs for the generated tests: {result.missing_inputs} (see {result.run_dir / 'autotests' / 'MISSING.md'})")
    if args.publish is not None:
        try:
            done = publish_run(result.run_dir, args.publish or TARGETS, apply=args.apply,
                               jira_mode=args.jira_mode, qase_mode=args.qase_mode)
        except _ERRORS as exc:
            return _publish_failed(exc)
        _print_published(done, args.apply)
        _capture_published(result.run_dir, tuple(done), args.apply)
    return 0


def _print_run_dir(exc: Exception) -> None:
    """Say where the files of a run that did not finish are; nothing when it failed before it had a folder."""
    if getattr(exc, "run_dir", None):
        print(f"Artifacts in {exc.run_dir}", file=sys.stderr)  # type: ignore[attr-defined]


class _PrintDecisions(RunControl):
    """Shows what the AI orchestrator decided while the run goes on."""

    def decided(self, spec: AgentSpec, decision: Decision) -> None:
        """One line for an accepted answer, the remarks for a returned one."""
        print(f"orchestrator: {spec.id}: {decision.decision}", flush=True)
        if decision.problems:
            print(decision.remarks(), flush=True)


def _resolve_run_args(args: argparse.Namespace) -> None:
    """`--publish` takes optional targets and may stand before the source (`run --publish req.md`): the words after it that are
    not targets are the source."""
    if args.publish is None:
        targets, extra = None, []
    else:
        targets = [w for w in args.publish if w in TARGETS]
        extra = [w for w in args.publish if w not in TARGETS]
    if extra and args.source is None and len(extra) == 1:
        args.source, extra = extra[0], []
    if extra:
        raise ValueError(f"unknown publish target {extra[0]!r}; choose from {', '.join(TARGETS)}")
    if args.source is None:
        raise ValueError("the following arguments are required: source")
    args.publish = None if targets is None else tuple(dict.fromkeys(targets))


def _capture_published(run_dir: str | Path, targets: tuple[str, ...], applied: bool) -> None:
    """Take the screenshots right after publishing when a person has signed in before; never turns a finished publish into a failure."""
    from .evidence import FOLDER, capture, signed_in

    if not applied or not targets:
        return
    if not signed_in():
        print("No screenshots yet: sign in once with `qa-agent-pipeline evidence --sign-in`, later publishes take them automatically.")
        return
    try:
        taken = capture(run_dir, targets)
    except _ERRORS as exc:
        print(f"warning: published, but the screenshots are not complete: {exc}", file=sys.stderr)
        return
    print(f"Screenshots: {sum(map(len, taken.values()))}, saved in {Path(run_dir) / FOLDER}")


def _print_published(done: dict[str, list[str]], applied: bool) -> None:
    """Print what each target created; remind that nothing was sent when this was a dry run."""
    for target, items in done.items():
        print(f"{target}: {len(items)} item(s)")
        for item in items:
            print(f"  {item}")
    if not applied:
        print("Dry run: nothing was sent. Add --apply to create them.")


def _publish_failed(exc: Exception) -> int:
    """Report a publish error, list what was already created before it, and return exit code 1."""
    print(f"error: {exc}", file=sys.stderr)
    created = getattr(exc, "created", None)
    if created:
        print(f"Already created before the failure: {', '.join(created)} (see published.json in the run folder)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
