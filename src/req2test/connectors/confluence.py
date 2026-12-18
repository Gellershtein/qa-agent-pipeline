from __future__ import annotations

import re
from html.parser import HTMLParser

from .base import RequirementsSource
from .errors import ConfigError
from .http import JsonClient, Transport, basic_auth, env, urllib_transport

_BLOCK = {"p", "div", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table"}


class _StorageToText(HTMLParser):
    """Confluence storage format (XHTML + macros) -> readable Markdown-ish text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.out.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        self.out.append(data)

    def text(self) -> str:
        joined = "".join(self.out)
        return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", joined)).strip()


def storage_to_text(html: str) -> str:
    parser = _StorageToText()
    parser.feed(html)
    return parser.text()


def page_id_from(ref: str) -> str:
    """Accept a bare page id or a Confluence page URL (.../pages/12345/Title)."""
    m = re.search(r"/pages/(\d+)", ref) or re.fullmatch(r"(\d+)", ref.strip())
    if not m:
        raise ConfigError(f"cannot find a Confluence page id in {ref!r}")
    return m.group(1)


class ConfluenceSource(RequirementsSource):
    """Read one Confluence Cloud page as requirements text (REST API v2)."""

    def __init__(self, base_url: str, email: str, token: str, page: str, transport: Transport = urllib_transport) -> None:
        self.page_id = page_id_from(page)
        self.client = JsonClient(base_url, {"Authorization": basic_auth(email, token)}, transport)

    @classmethod
    def from_env(cls, page: str, transport: Transport = urllib_transport) -> "ConfluenceSource":
        # The same Atlassian site and API token serve Jira and Confluence, so JIRA_* is a valid fallback.
        base = env("CONFLUENCE_URL", "JIRA_BASE_URL", "JIRA_URL").rstrip("/").removesuffix("/wiki")
        return cls(base, env("CONFLUENCE_EMAIL", "JIRA_EMAIL"), env("CONFLUENCE_API_TOKEN", "JIRA_API_TOKEN"), page, transport)

    def load(self) -> str:
        data = self.client.request("GET", f"/wiki/api/v2/pages/{self.page_id}", params={"body-format": "storage"})
        text = storage_to_text(data.get("body", {}).get("storage", {}).get("value", ""))
        if not text:
            raise ConfigError(f"Confluence page {self.page_id} has no readable text")
        return f"# {data.get('title', 'Untitled')}\n\n{text}"
