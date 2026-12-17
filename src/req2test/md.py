from __future__ import annotations

import re


def sections(markdown: str) -> dict[str, str]:
    """Split a Markdown answer on `## Heading` lines. Keys are lower-cased headings."""
    parts = re.split(r"^##\s+(.+?)\s*$", markdown, flags=re.MULTILINE)
    return {parts[i].strip().lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
