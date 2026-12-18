from __future__ import annotations

import argparse
import sys

from .config import load_dotenv
from .connectors import ApiError, ConfigError, ConfluenceSource, FileSource
from .gates import HumanEscalation
from .pipeline import run_pipeline
from .providers import PROVIDER_NAMES, ProviderError, get_provider


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="req2test", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run the pipeline on a requirements file")
    run.add_argument("source", help="requirements file, or confluence:<page id or URL>")
    run.add_argument("--provider", choices=PROVIDER_NAMES, help="default: R2T_PROVIDER or claude")
    run.add_argument("--out", default="runs", help="output directory (default: runs)")

    sub.add_parser("providers", help="list available model providers")

    args = p.parse_args(argv)
    load_dotenv()
    if args.cmd == "providers":
        print("\n".join(PROVIDER_NAMES))
        return 0

    try:
        provider = get_provider(args.provider)
        if args.source.startswith("confluence:"):
            requirements = ConfluenceSource.from_env(args.source.removeprefix("confluence:")).load()
        else:
            requirements = FileSource(args.source).load()
        result = run_pipeline(requirements, provider, args.out)
    except HumanEscalation as exc:
        print(f"Stopped for a human decision: {exc}", file=sys.stderr)
        return 2
    except (ProviderError, ApiError, ConfigError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Done. Artifacts in {result.run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
