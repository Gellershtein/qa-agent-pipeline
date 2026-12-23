"""Agent definitions and skills: Markdown files with a small frontmatter, the single source of every system prompt.

`agent_defs/<id>.md` says who the agent is (role, skill, artifact); `skills/<name>/SKILL.md` says what it does
(when to use it, input, algorithm, output contract, limits, injection defence, done criteria). The same files are
exported for other agent runtimes with `qa-agent-pipeline export`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources

# `---` frontmatter `---` body, at the very start of the file
_FRONT = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
# the only `## ` headings that start a skill section; other `## ` lines belong to the output contract text
SKILL_SECTIONS = (
    "When to use", "Input", "Algorithm", "Output contract", "Limits", "Injection defence", "Done when",
)


@dataclass(frozen=True)
class Definition:
    """A parsed Markdown definition: `meta` is the frontmatter key/value pairs, `body` the text after it."""

    meta: dict[str, str]
    body: str


def parse_definition(text: str) -> Definition:
    """Split a definition file into frontmatter (`key: value` lines between `---` fences) and body.

    Raises ValueError when the frontmatter block is missing or a line in it is not `key: value`."""
    m = _FRONT.match(text.replace("\r\n", "\n").replace("\r", "\n"))
    if not m:
        raise ValueError("a definition must start with a --- frontmatter block")
    meta = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            raise ValueError(f"bad frontmatter line: {line!r}")
        meta[key.strip()] = value.strip()
    return Definition(meta, m.group(2).strip("\n"))


def _read(path: str) -> Definition:
    """Read a definition packaged inside `qa-agent-pipeline` (works from an installed wheel as well as a checkout)."""
    return parse_definition(resources.files("qa_agent_pipeline").joinpath(path).read_text("utf-8"))


def load_agent(agent_id: str) -> Definition:
    """The agent definition `agent_defs/<id>.md`: role text plus the name of the skill it uses."""
    return _read(f"agent_defs/{agent_id}.md")


def load_skill(name: str) -> Definition:
    """The skill definition `skills/<name>/SKILL.md`: the procedure and output contract in prose."""
    return _read(f"skills/{name}/SKILL.md")


def skill_sections(skill: Definition) -> dict[str, str]:
    """The `## Heading` sections of a skill. `## Output contract` ends where `## Limits` starts, so the headings that are
    part of the answer (Summary, Findings, ...) are kept inside it by taking only the known skill headings."""
    names = "|".join(re.escape(n) for n in SKILL_SECTIONS)
    parts = re.split(rf"^## ({names})\s*$", skill.body, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def compose_prompt(agent_id: str) -> str:
    """Role text of the agent followed by the body of its skill."""
    agent = load_agent(agent_id)
    skill = load_skill(agent.meta["skill"])
    return f"{agent.body}\n\n{skill.body}\n"
