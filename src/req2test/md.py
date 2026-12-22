from __future__ import annotations

import re

_HEADING = re.compile(r"^##\s+(.+?)\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def _scan(markdown: str) -> tuple[dict[str, str], list[str]]:
    found: dict[str, list[str]] = {}
    duplicates: list[str] = []
    current: list[str] | None = None
    fence = ""
    for line in markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        mark = _FENCE.match(line)
        if mark:
            if not fence:
                fence = mark.group(1)
            elif mark.group(1) == fence:
                fence = ""
        heading = None if fence or mark else _HEADING.match(line)
        if heading:
            key = heading.group(1).strip().lower()
            if key in found:
                if key not in duplicates:
                    duplicates.append(key)
                current = []  # the repeat is reported by `duplicate_headings`; the first section stays
            else:
                current = found[key] = []
        elif current is not None:
            current.append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}, duplicates


def sections(markdown: str) -> dict[str, str]:
    """Split a Markdown answer on `## Heading` lines. Keys are lower-cased headings.

    Lines inside fenced code blocks are never headings. When a heading repeats, the first section is kept."""
    return _scan(markdown)[0]


def duplicate_headings(markdown: str) -> list[str]:
    """Lower-cased `## Heading` names that appear more than once outside code fences."""
    return _scan(markdown)[1]


_VERDICT = re.compile(r"[\s*_`]*(READY|NEEDS_CLARIFICATION)\b", re.IGNORECASE)


def verdict_word(body: str) -> str:
    """The first word of the Verdict body decides (READY or NEEDS_CLARIFICATION); text after it is a comment.
    Returns "" when the body does not start with one of the two."""
    m = _VERDICT.match(body)
    return m.group(1).upper() if m else ""
