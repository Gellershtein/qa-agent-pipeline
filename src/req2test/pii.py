from __future__ import annotations

import re
from dataclasses import dataclass, field

# Heuristic masking of personal data and secrets before text is sent to a model.
# It reduces leakage; it does not guarantee that nothing sensitive remains.

_SECRET_PARAMS = r"(?:access_token|token|api[_-]?key|apikey|key|secret|password|passwd|pwd|session|sig|signature|auth)"

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # secrets first, so later patterns do not cut them up
    ("SECRET", re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("SECRET", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("SECRET", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("SECRET", re.compile(r"\bATATT[A-Za-z0-9_=-]{20,}\b")),
    ("SECRET", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("SECRET", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("SECRET", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b")),
    ("CARD", re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")),  # validated with Luhn below
    ("PHONE", re.compile(r"(?<![\w+])(?:\+\d{1,3}[\s-]?|8[\s-]?)\(?\d{3}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)")),
    ("PHONE", re.compile(r"(?<![\w+])\+\d[\d\s()-]{8,14}\d(?!\d)")),
    ("IP", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
]
_URL_SECRET = re.compile(rf"(?i)([?&]{_SECRET_PARAMS}=)[^&\s#\"')>]+")
_ASSIGNED_SECRET = re.compile(rf"(?i)\b({_SECRET_PARAMS}\s*[:=]\s*)(?!\*\*\*|\[)[^\s,;\"']{{6,}}")


def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def _valid_ip(text: str) -> bool:
    return all(0 <= int(p) <= 255 for p in text.split("."))


@dataclass
class PiiReport:
    counts: dict[str, int] = field(default_factory=dict)

    def add(self, kind: str) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def mask_pii(text: str) -> tuple[str, PiiReport]:
    """Replace emails, phones, bank cards, IBANs, IPs and secrets with `[KIND]` placeholders."""
    report = PiiReport()

    def sub_url(m: re.Match[str]) -> str:
        report.add("SECRET")
        return f"{m.group(1)}***"

    def sub_assigned(m: re.Match[str]) -> str:
        report.add("SECRET")
        return f"{m.group(1)}***"

    text = _URL_SECRET.sub(sub_url, text)
    text = _ASSIGNED_SECRET.sub(sub_assigned, text)

    for kind, pattern in _PATTERNS:

        def repl(m: re.Match[str], kind: str = kind) -> str:
            raw = m.group(0)
            if kind == "CARD" and not _luhn(re.sub(r"\D", "", raw)):
                return raw
            if kind == "IP" and not _valid_ip(raw):
                return raw
            report.add(kind)
            return f"[{kind}]"

        text = pattern.sub(repl, text)
    return text, report
