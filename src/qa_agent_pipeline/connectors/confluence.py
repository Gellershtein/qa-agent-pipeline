"""Requirements source: reads one Confluence Cloud page and returns it as Markdown-like text.

Owns: page id/URL parsing, the REST v2 call, and the storage-format (XHTML + macros) to text conversion.
Never writes to Confluence and never talks to a host other than the configured one.
Called by the CLI/pipeline through `ConfluenceSource.load()` when the requirements come from Confluence.
"""
from __future__ import annotations

import os
import re
import urllib.parse
from html.parser import HTMLParser

from .base import RequirementsSource
from .errors import ConfigError
from .http import JsonClient, Transport, basic_auth, env, urllib_transport

# Default cap on page text handed to the model; longer pages are cut with a visible warning.
DEFAULT_MAX_SOURCE_CHARS = 200_000
# Tags whose content is dropped entirely.
_SKIP = {"script", "style"}
# Tags that start/end a new line in the output.
_BLOCK = {"p", "div", "br", "tr", "table", "hr", "pre", "blockquote", "ac:task-list"}
# Callout-style macros rendered as Markdown block quotes.
_QUOTED = {"info", "note", "warning", "tip", "panel"}


def max_source_chars() -> int:
    """Return the page text limit: `R2T_MAX_SOURCE_CHARS` if it is a positive integer, else the default."""
    try:
        value = int(os.environ.get("R2T_MAX_SOURCE_CHARS", "").strip() or DEFAULT_MAX_SOURCE_CHARS)
    except ValueError:
        return DEFAULT_MAX_SOURCE_CHARS
    return value if value > 0 else DEFAULT_MAX_SOURCE_CHARS


def _quote(text: str) -> str:
    """Prefix every line with `> ` (blank lines become a bare `>`) to form a Markdown block quote."""
    return "\n".join("> " + line if line.strip() else ">" for line in text.strip().splitlines())


class _StorageToText(HTMLParser):
    """Confluence storage format (XHTML + macros) -> readable Markdown text.

    Hidden content (HTML comments) is kept as `[hidden comment: ...]` so that both the model and the
    injection detector see it. Scripts and styles are dropped.

    The parser keeps stacks (`bufs`, `macros`, `lists`, `tables`, ...) so nested lists, tables and macros
    close in the right order; `text()` flushes anything left open by malformed input.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bufs: list[list[str]] = [[]]
        self.macros: list[dict] = []
        self.lists: list[list] = []
        self.tables: list[dict] = []
        self.images: list[dict] = []
        self.links: list[dict] = []
        self.tasks: list[dict] = []
        self.params: list[str] = []
        self.skip = 0
        self.in_code_body = 0

    # -- helpers ---------------------------------------------------------------------------
    def _w(self, text: str) -> None:
        """Append text to the innermost open buffer."""
        self.bufs[-1].append(text)

    def _pop(self) -> str:
        """Close the innermost buffer and return its text."""
        return "".join(self.bufs.pop())

    # -- parser events ---------------------------------------------------------------------
    def handle_starttag(self, tag: str, attrs) -> None:
        """Open headings, lists, tables, macros, tasks and images; open a buffer where content must be captured."""
        a = dict(attrs)
        if tag in _SKIP:
            self.skip += 1
        elif self.skip:
            return
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._w("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in ("ul", "ol"):
            self.lists.append([tag, 0])
            if len(self.lists) == 1:
                self._w("\n")
        elif tag == "li" and self.lists:
            kind = self.lists[-1]
            kind[1] += 1
            marker = f"{kind[1]}. " if kind[0] == "ol" else "- "
            self._w("\n" + "  " * (len(self.lists) - 1) + marker)
        elif tag == "li":
            self._w("\n- ")
        elif tag == "table":
            self.tables.append({"rows": [], "row": None, "header_done": False, "lines": []})
            self._w("\n")
        elif tag == "tr" and self.tables:
            self.tables[-1]["row"] = []
        elif tag in ("td", "th") and self.tables:
            self.bufs.append([])
        elif tag == "ac:structured-macro":
            self.macros.append({"name": a.get("ac:name", ""), "params": {}, "plain": "", "buf": len(self.bufs)})
            self.bufs.append([])
        elif tag == "ac:parameter" and self.macros:
            self.params.append(a.get("ac:name", ""))
            self.bufs.append([])
        elif tag == "ac:plain-text-body" and self.macros:
            self.in_code_body += 1
            self.bufs.append([])
        elif tag == "ac:task-list":
            self._w("\n")
        elif tag == "ac:task":
            self.tasks.append({"done": False, "body": ""})
        elif tag == "ac:task-status":
            self.bufs.append([])
        elif tag == "ac:task-body":
            self.bufs.append([])
        elif tag in ("del", "s", "strike"):  # struck out text is no longer valid; without a mark it reads as valid
            self._w("~~")
        elif tag == "sup":
            self._w("^")
        elif tag == "time":
            self._w(a.get("datetime") or "")
        elif tag == "ac:emoticon":
            self._w(a.get("ac:emoji-fallback") or f"({a.get('ac:name') or 'emoji'})")
        elif tag == "ac:link":
            self.links.append({"title": "", "buf": self.bufs[-1], "at": len(self.bufs[-1])})
        elif tag in ("ri:page", "ri:blog-post") and self.links:
            self.links[-1]["title"] = a.get("ri:content-title") or ""
        elif tag == "ac:image":
            self.images.append({"name": ""})
        elif tag == "ri:attachment" and self.images:
            self.images[-1]["name"] = a.get("ri:filename", "")
        elif tag == "ri:attachment" and self.links:
            self.links[-1]["title"] = a.get("ri:filename") or ""
        elif tag == "ri:url" and self.images and not self.images[-1]["name"]:
            self.images[-1]["name"] = a.get("ri:value", "")
        elif tag == "blockquote":
            self.bufs.append([])
        elif tag in _BLOCK:
            self._w("\n")

    def handle_endtag(self, tag: str) -> None:
        """Close the construct opened by the matching start tag and write its Markdown form."""
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in ("ul", "ol") and self.lists:
            self.lists.pop()
            if not self.lists:
                self._w("\n")
        elif tag in ("td", "th") and self.tables and len(self.bufs) > 1:
            cell = " ".join(self._pop().split()).replace("|", "\\|")
            if self.tables[-1]["row"] is not None:
                self.tables[-1]["row"].append(cell)
        elif tag == "tr" and self.tables and self.tables[-1]["row"] is not None:
            table = self.tables[-1]
            row, table["row"] = table["row"], None
            table["lines"].append("| " + " | ".join(row) + " |")
            if not table["header_done"]:
                table["header_done"] = True
                table["lines"].append("|" + " --- |" * max(1, len(row)))
        elif tag == "table" and self.tables:
            self._w("\n".join(self.tables.pop()["lines"]) + "\n")
        elif tag == "ac:parameter" and self.params and len(self.bufs) > 1:
            name = self.params.pop()
            value = " ".join(self._pop().split())
            if self.macros:
                self.macros[-1]["params"][name] = value
        elif tag == "ac:plain-text-body" and self.in_code_body:
            self.in_code_body -= 1
            text = self._pop()
            if self.macros:
                self.macros[-1]["plain"] = text.strip("\n")
        elif tag == "ac:task-status" and self.tasks:
            self.tasks[-1]["done"] = self._pop().strip().lower() == "complete"
        elif tag == "ac:task-body" and self.tasks:
            self.tasks[-1]["body"] = " ".join(self._pop().split())
        elif tag == "ac:task" and self.tasks:
            task = self.tasks.pop()
            self._w(f"\n- [{'x' if task['done'] else ' '}] {task['body']}")
        elif tag in ("del", "s", "strike"):
            self._w("~~")
        elif tag == "ac:link" and self.links:
            link = self.links.pop()
            if not "".join(link["buf"][link["at"]:]).strip():  # no text of its own: Confluence shows the title of the page
                self._w(link["title"])
        elif tag == "ac:image" and self.images:
            self._w(f"[image: {self.images.pop()['name'] or 'unnamed'}]")
        elif tag == "blockquote" and len(self.bufs) > 1:
            self._w("\n" + _quote(self._pop()) + "\n")
        elif tag == "ac:structured-macro" and self.macros:
            self._close_macro()
        elif tag in _BLOCK:
            self._w("\n")

    def _close_macro(self) -> None:
        """Render a finished `ac:structured-macro` (code, callouts, expand, status, jira, ...) by its name.

        Unknown macros keep their body text so no content is silently lost.
        """
        macro = self.macros.pop()
        while len(self.bufs) > macro["buf"] + 1:  # unclosed children
            self._pop()
        body = self._pop().strip()
        name, params = macro["name"], macro["params"]
        if name == "code":
            lang = params.get("language", "")
            self._w(f"\n```{lang}\n{macro['plain'] or body}\n```\n")
        elif name in _QUOTED:
            title = params.get("title", "")
            text = (f"**{title}**\n" if title else "") + body
            self._w("\n" + _quote(text) + "\n")
        elif name == "expand":
            title = params.get("title", "")
            self._w(f"\n**{title}**\n{body}\n" if title else f"\n{body}\n")
        elif name == "status":
            self._w(f"[{(params.get('title') or 'STATUS').upper()}]")
        elif name == "jira":
            self._w(params.get("key") or params.get("jqlQuery") or "")
        elif name in ("noformat", "html"):
            self._w(f"\n```\n{macro['plain'] or body}\n```\n")
        else:
            self._w(("\n" + body + "\n") if body else (macro["plain"] and "\n" + macro["plain"] + "\n" or ""))

    def handle_data(self, data: str) -> None:
        """Copy text content unless inside a skipped tag."""
        if not self.skip:
            self._w(data)

    def handle_comment(self, data: str) -> None:
        """Keep HTML comments as visible `[hidden comment: ...]` text (hidden instructions must not stay invisible)."""
        if not self.skip and data.strip():
            self._w(f"[hidden comment: {' '.join(data.split())}]")

    def unknown_decl(self, data: str) -> None:
        """Unwrap CDATA sections into plain text."""
        if data.startswith("CDATA[") and not self.skip:
            self._w(data[6:])

    def text(self) -> str:
        """Return the final text: merge unclosed buffers, trim trailing spaces, collapse 3+ blank lines to one."""
        while len(self.bufs) > 1:
            self.bufs[-2].extend(self.bufs.pop())
        joined = "".join(self.bufs[0])
        joined = re.sub(r"[ \t]+\n", "\n", joined)
        return re.sub(r"\n{3,}", "\n\n", joined).strip()


def storage_to_text(html: str) -> str:
    """Convert Confluence storage-format markup to readable Markdown text."""
    parser = _StorageToText()
    parser.feed(html)
    parser.close()
    return parser.text()


def page_id_from(ref: str) -> str:
    """Accept a bare page id or a page URL: .../pages/12345/Title, .../api/v2/pages/12345, ...?pageId=12345."""
    ref = ref.strip()
    m = (
        re.fullmatch(r"(\d+)", ref)
        or re.search(r"[?&]pageId=(\d+)", ref)
        or re.search(r"/pages/(\d+)(?:[/?#]|$)", ref)
    )
    if not m:
        raise ConfigError(f"cannot find a Confluence page id in {ref!r}")
    return m.group(1)


def _host(url: str) -> str:
    """Lower-cased host name of a URL, or an empty string."""
    return (urllib.parse.urlsplit(url).hostname or "").lower()


class ConfluenceSource(RequirementsSource):
    """Read one Confluence Cloud page as requirements text (REST API v2). Read-only.

    Raises `ConfigError` for a non-https base URL, a page link on a different host (so credentials are never
    sent to a foreign host) or an unparsable page reference.
    """

    def __init__(self, base_url: str, email: str, token: str, page: str, transport: Transport = urllib_transport) -> None:
        base_url = base_url.strip().rstrip("/").removesuffix("/wiki")
        if urllib.parse.urlsplit(base_url).scheme != "https" or not _host(base_url):
            raise ConfigError("the Confluence base URL must start with https://")
        if re.match(r"(?i)https?://", page.strip()) and _host(page.strip()) != _host(base_url):
            raise ConfigError(
                f"the page link points to {_host(page.strip())}, but the configured Confluence host is {_host(base_url)}"
            )
        self.page_id = page_id_from(page)
        self.client = JsonClient(base_url, {"Authorization": basic_auth(email, token)}, transport)

    @classmethod
    def from_env(cls, page: str, transport: Transport = urllib_transport) -> "ConfluenceSource":
        """Build a source from environment variables (`CONFLUENCE_*`, falling back to `JIRA_*`)."""
        # The same Atlassian site and API token serve Jira and Confluence, so JIRA_* is a valid fallback.
        base = env("CONFLUENCE_URL", "JIRA_BASE_URL", "JIRA_URL")
        return cls(base, env("CONFLUENCE_EMAIL", "JIRA_EMAIL"), env("CONFLUENCE_API_TOKEN", "JIRA_API_TOKEN"), page, transport)

    def load(self) -> str:
        """Fetch the page and return `# title`, a version line and the body text, cut to `max_source_chars()`.

        Raises `ConfigError` when the page has no readable text. A truncated page gets a visible WARNING so
        downstream stages know the requirements are incomplete.
        """
        data = self.client.request("GET", f"/wiki/api/v2/pages/{self.page_id}", params={"body-format": "storage"})
        text = storage_to_text(data.get("body", {}).get("storage", {}).get("value", ""))
        if not text:
            raise ConfigError(f"Confluence page {self.page_id} has no readable text")
        title = data.get("title", "Untitled")
        version = (data.get("version") or {}).get("number")
        meta = f"Confluence page {self.page_id}" + (f", version {version}" if version is not None else "")
        header = f"# {title}\n\n_{meta}_\n\n"
        limit = max_source_chars()
        if len(text) > limit:
            header += f"> WARNING: the page text was cut at {limit} of {len(text)} characters (R2T_MAX_SOURCE_CHARS); the requirements below are incomplete.\n\n"
            text = text[:limit]
        return header + text
