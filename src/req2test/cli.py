from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import load_dotenv
from .connectors import ApiError, ConfigError, ConfluenceSource, FileSource
from .gates import HumanEscalation
from .pipeline import run_pipeline
from .publish import MODES, TARGETS, publish_run
from .providers import PROVIDER_NAMES, ProviderError, get_provider


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="req2test", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run the pipeline on a requirements file")
    run.add_argument("source", help="requirements file, or confluence:<page id or URL>")
    run.add_argument("--provider", choices=PROVIDER_NAMES, help="default: R2T_PROVIDER or claude")
    run.add_argument("--out", default="runs", help="output directory (default: runs)")
    run.add_argument("--keep-pii", action="store_true", help="do not mask personal data and secrets before sending to the model")
    run.add_argument("--publish", nargs="*", choices=TARGETS, metavar="TARGET",
                     help="after a clean run, publish to jira and/or qase (no target = both): Jira first, then Qase; a dry run unless --apply")
    run.add_argument("--apply", action="store_true", help="with --publish: really create issues/cases")
    run.add_argument("--jira-mode", choices=MODES, default="mcp", help="with --publish: mcp (an agent with Atlassian MCP tools) or rest")
    run.add_argument("--qase-mode", choices=MODES, default="mcp", help="with --publish: mcp (an agent with Qase MCP tools) or rest")

    sub.add_parser("providers", help="list available model providers")

    ev = sub.add_parser("eval", help="score the agents on known cases (deterministic checks, optional model judge)")
    ev.add_argument("--cases", default="evals/cases", help="folder with *.json cases (default: evals/cases)")
    ev.add_argument("--provider", nargs="+", choices=PROVIDER_NAMES, default=["claude"], help="providers to compare")
    ev.add_argument("--judge", choices=[*PROVIDER_NAMES, "none"], default="none", help="provider used as judge (default: none)")
    ev.add_argument("--only", nargs="+", help="run only these case ids")
    ev.add_argument("--out", default="evals/results", help="where to save the JSON and Markdown report")
    ev.add_argument("--repeats", type=int, default=1, help="run every case N times: one run proves little for a non-deterministic system")
    ev.add_argument("--judge-votes", type=int, default=1, help="ask the judge N times per criterion (odd) and take the majority")
    ev.add_argument("--gate", action="store_true", help="apply the quality gate to every provider; exit 1 if it fails")
    ev.add_argument("--keep", metavar="DIR", help="keep every run's raw artifacts under DIR/<provider>/<case id>/")
    ev.add_argument("--min-pass", type=float, default=0.0, help="exit with 1 if a provider's case pass rate is lower")

    bot = sub.add_parser("bot", help="run the Telegram bot (requirements in, artifacts out)")
    bot.add_argument("--provider", choices=PROVIDER_NAMES, help="default: R2T_PROVIDER or claude")

    pub = sub.add_parser("publish", help="publish a finished run to Jira (tasks) and/or Qase (test cases)")
    pub.add_argument("run_dir", help="a runs/<timestamp> folder")
    pub.add_argument("--to", nargs="+", choices=TARGETS, default=list(TARGETS))
    pub.add_argument("--jira-mode", choices=MODES, default="mcp", help="mcp: an agent with Atlassian MCP tools (default); rest: direct API")
    pub.add_argument("--qase-mode", choices=MODES, default="mcp", help="mcp: an agent with Qase MCP tools (default); rest: direct API")
    pub.add_argument("--apply", action="store_true", help="really create issues/cases; without it nothing is sent")
    pub.add_argument("--again", action="store_true", help="publish a target again even though published.json says it finished")

    args = p.parse_args(argv)
    load_dotenv()
    if args.cmd == "providers":
        print("\n".join(PROVIDER_NAMES))
        return 0

    if args.cmd == "eval":
        from .evals import evaluate_gate, load_cases, markdown, metrics, run_suite, save

        try:
            cases = load_cases(args.cases)
            if args.only:
                cases = [c for c in cases if c.id in args.only]
                if not cases:
                    raise ValueError(f"no case matches {args.only}")
            judge = None if args.judge == "none" else get_provider(args.judge)
            keep = Path(args.keep) if args.keep else None
            by_provider, meta = run_suite(
                cases, {p: get_provider(p) for p in args.provider}, judge, keep, max(1, args.repeats), args.judge_votes, args.cases
            )
        except (ProviderError, ConfigError, ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        gates = {p: evaluate_gate(rs) for p, rs in by_provider.items()} if args.gate else None
        print(markdown(by_provider, meta, gates))
        print(f"Saved: {save(by_provider, args.out, meta, gates)}")
        worst = min(metrics(rs)["case_pass_rate"] for rs in by_provider.values())
        gate_failed = gates is not None and not all(g.passed for g in gates.values())
        return 1 if worst < args.min_pass or gate_failed else 0

    if args.cmd == "bot":
        from .telegram_bot import Bot

        try:
            bot = Bot.from_env(get_provider(args.provider))
        except (ConfigError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print("Bot started. Press Ctrl+C to stop.", flush=True)
        try:
            bot.run_forever()
        except KeyboardInterrupt:
            return 0

    if args.cmd == "publish":
        try:
            done = publish_run(args.run_dir, tuple(args.to), apply=args.apply, jira_mode=args.jira_mode,
                               qase_mode=args.qase_mode, again=args.again)
        except (ApiError, ConfigError, ProviderError, OSError) as exc:
            return _publish_failed(exc)
        _print_published(done, args.apply)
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
        result = run_pipeline(requirements, provider, args.out, mask=not args.keep_pii)
    except HumanEscalation as exc:
        print(f"Stopped for a human decision: {exc}", file=sys.stderr)
        return 2
    except (ProviderError, ApiError, ConfigError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if result.pii.total:
        print(f"Masked {result.pii.total} personal-data/secret item(s) before sending: {result.pii.counts}")
    print(f"Done. Artifacts in {result.run_dir}")
    if args.publish is not None:
        try:
            done = publish_run(result.run_dir, tuple(args.publish) or TARGETS, apply=args.apply,
                               jira_mode=args.jira_mode, qase_mode=args.qase_mode)
        except (ApiError, ConfigError, ProviderError, OSError) as exc:
            return _publish_failed(exc)
        _print_published(done, args.apply)
    return 0


def _print_published(done: dict[str, list[str]], applied: bool) -> None:
    for target, items in done.items():
        print(f"{target}: {len(items)} item(s)")
        for item in items:
            print(f"  {item}")
    if not applied:
        print("Dry run: nothing was sent. Add --apply to create them.")


def _publish_failed(exc: Exception) -> int:
    print(f"error: {exc}", file=sys.stderr)
    created = getattr(exc, "created", None)
    if created:
        print(f"Already created before the failure: {', '.join(created)} (see published.json in the run folder)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
