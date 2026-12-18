from __future__ import annotations

import argparse
import sys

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

    sub.add_parser("providers", help="list available model providers")

    bot = sub.add_parser("bot", help="run the Telegram bot (requirements in, artifacts out)")
    bot.add_argument("--provider", choices=PROVIDER_NAMES, help="default: R2T_PROVIDER or claude")

    pub = sub.add_parser("publish", help="publish a finished run to Jira (tasks) and/or Qase (test cases)")
    pub.add_argument("run_dir", help="a runs/<timestamp> folder")
    pub.add_argument("--to", nargs="+", choices=TARGETS, default=list(TARGETS))
    pub.add_argument("--jira-mode", choices=MODES, default="mcp", help="mcp: an agent with Atlassian MCP tools (default); rest: direct API")
    pub.add_argument("--qase-mode", choices=MODES, default="mcp", help="mcp: an agent with Qase MCP tools (default); rest: direct API")
    pub.add_argument("--apply", action="store_true", help="really create issues/cases; without it nothing is sent")

    args = p.parse_args(argv)
    load_dotenv()
    if args.cmd == "providers":
        print("\n".join(PROVIDER_NAMES))
        return 0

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
            done = publish_run(args.run_dir, tuple(args.to), apply=args.apply, jira_mode=args.jira_mode, qase_mode=args.qase_mode)
        except (ApiError, ConfigError, ProviderError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for target, items in done.items():
            print(f"{target}: {len(items)} item(s)")
            for item in items:
                print(f"  {item}")
        if not args.apply:
            print("Dry run: nothing was sent. Add --apply to create them.")
        return 0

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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
