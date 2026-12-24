"""Removing what a run published: the Jira issues and Qase cases listed in its `published.json`.

Role: the postcondition of a published run. Only keys that the receipt says this run created are deleted; items it found
already there (`(exists) KEY`) are not. Defaults to a dry run. Every deletion is written to the receipt at once, so an
interrupted cleanup continues where it stopped. Called by `cli` (`cleanup`).
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .connectors import JiraTracker, QaseManagement
from .connectors.errors import ConfigError, PermissionDenied
from .publish import TARGETS, write_receipt

_KEY = re.compile(r"[A-Z][A-Z0-9]*-[1-9]\d*")


def read_receipt(run: Path) -> dict:
    """The run's `published.json`; a run without one published nothing, which is reported as an error."""
    path = run / "published.json"
    if not path.is_file():
        raise ConfigError(f"{run} has no published.json: nothing was published from this run")
    try:
        data = json.loads(path.read_text("utf-8"))
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} is not a receipt")
    return data


def keys_to_delete(receipt: dict, target: str) -> list[str]:
    """Keys created for `target` by any publish of this run and not deleted yet, oldest first."""
    entry = receipt.get(target) or {}
    created = [item for e in [*entry.get("history", []), entry] for item in e.get("items", [])]
    gone = set(receipt.get("cleanup", {}).get(target, {}).get("deleted", []))
    return [k for k in dict.fromkeys(created) if _KEY.fullmatch(k) and k not in gone]


def _record_deleted(run: Path, target: str, key: str) -> None:
    """Add one deleted key to the receipt."""
    receipt = read_receipt(run)
    entry = receipt.setdefault("cleanup", {}).setdefault(target, {"deleted": []})
    entry["deleted"].append(key)
    entry["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_receipt(run, receipt)


def cleanup_run(run_dir: str | Path, targets: tuple[str, ...], apply: bool = False, need_evidence: bool = False) -> dict[str, list[str]]:
    """Delete what the run published and return the keys per target. Without `apply` it only lists them.

    With `need_evidence` nothing is deleted until every item has a picture in the run folder (`qa-agent-pipeline evidence`).

    Both services are cleaned through their REST APIs, never by an agent: the Qase MCP server wants a person to confirm
    every deletion, which an unattended agent cannot do. Settings and the project of every key are checked before the first deletion."""
    run = Path(run_dir)
    receipt = read_receipt(run)
    plan = {t: keys for t in TARGETS if t in targets and (keys := keys_to_delete(receipt, t))}
    for target in targets:
        if (receipt.get(target) or {}).get("complete") is False:
            print(f"warning: the last publish to {target} did not finish, so items may exist that published.json does not list; "
                  "check the project by hand", file=sys.stderr)
    if not apply:
        return plan
    if need_evidence:
        from .evidence import missing_evidence

        if lacking := missing_evidence(run, plan):
            raise ConfigError(
                f"{len(lacking)} item(s) have no screenshot yet ({', '.join(lacking[:3])}), nothing was deleted. "
                f"Take them with `qa-agent-pipeline evidence {run}`, or add --without-evidence"
            )
    cleaners = {}
    for target, keys in plan.items():
        if target == "jira":
            cleaner = JiraTracker.from_env(dry_run=False)
            project, delete = cleaner.project_key, cleaner.delete_issues
        else:
            cleaner = QaseManagement.from_env(dry_run=False)
            project, delete = cleaner.project_code, cleaner.delete_cases
        foreign = [k for k in keys if k.rsplit("-", 1)[0] != project]
        if foreign:
            raise ConfigError(f"{target}: {', '.join(foreign[:3])} is outside the configured project {project}, nothing was deleted")
        cleaners[target] = delete
    for target, delete in cleaners.items():
        try:
            delete(plan[target], lambda key, target=target: _record_deleted(run, target, key))
        except PermissionDenied as exc:
            if target != "qase":
                raise
            own = f"qa-agent-pipeline {run.name}"
            suite = receipt[target].get("suite") or own
            # a suite with a name from the settings can hold the cases of other runs
            advice = f"Delete the suite of this run (`{own}`) or these cases" if suite == own else f"In the suite `{suite}` delete only these cases"
            raise ConfigError(f"{exc}\n{advice} by hand in Qase: {', '.join(keys_to_delete(read_receipt(run), target))}") from exc
    return plan
