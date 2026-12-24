"""Heuristic masking of personal data and secrets in requirements before any model sees them.

Runs at the start of the flow (called by the pipeline) and returns the masked text plus a count per kind, never the
masked values. It reduces leakage only: patterns and checksums can miss unusual shapes, so it is not a guarantee.
It must not change the meaning of ordinary words, hence the extra checks for ambiguous names and numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .injection import normalize_text

# Heuristic masking of personal data and secrets before text is sent to a model.
# It reduces leakage; it does not guarantee that nothing sensitive remains.

# Query-string parameter names whose values are masked in URLs.
_SECRET_PARAMS = r"(?:access_token|token|api[_-]?key|apikey|key|secret|password|passwd|pass|pwd|session|sig|signature|auth)"
# Names that are secrets almost every time they are followed by a value, and names that are often ordinary words.
# `client_secret` needs no prefix here: a name may start after `_` or `-`, and an open-ended prefix is slow on `a-a-a-...`.
_STRONG_NAME = (
    r"(?:password|passwd|pass|pwd|secret(?:[_-]access)?(?:[_-]?key)?"
    r"|api[_-]?key|apikey|access[_-]?token|private[_-]?key|auth[_-]?token)"
)
_WEAK_NAME = r"(?:token|key|session|sig|signature|auth)"
# The same names in Russian: password, secret, API key; and token, key, which are often ordinary words.
_STRONG_NAME = rf"(?:{_STRONG_NAME}|парол[а-я]*|секретн[а-я]+\s+ключ[а-я]*|секрет|ключ[а-я]*\s+api|api[- ]ключ[а-я]*)"
_WEAK_NAME = rf"(?:{_WEAK_NAME}|токен[а-я]*|ключ[а-я]*)"
# "Primary key: order_id_2" names a column, not a secret.
_DATABASE_KEY = re.compile(r"(?i)(?:primary|foreign|unique|первичн[а-я]+|внешн[а-я]+|уникальн[а-я]+)\s+$")

# Ordered (kind, regex) pairs applied one by one; order matters because earlier matches are replaced first.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # secrets first, so later patterns do not cut them up
    ("SECRET", re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("SECRET", re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}")),
    ("SECRET", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("SECRET", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*")),
    ("SECRET", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("SECRET", re.compile(r"\bATATT[A-Za-z0-9_=-]{20,}\b")),
    ("SECRET", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("SECRET", re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}")),  # Telegram bot
    ("SECRET", re.compile(r"https://hooks\.slack\.com/[A-Za-z0-9/_-]+")),
    ("SECRET", re.compile(r"\bAIza[A-Za-z0-9_-]{30,}")),  # Google API key
    ("SECRET", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("SECRET", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b")),
    ("CARD", re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")),  # validated with Luhn below
    ("PHONE", re.compile(r"(?<![\w+])(?:\+\d{1,3}[\s-]?|8[\s-]?)\(?\d{3}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)")),
    ("PHONE", re.compile(r"(?<![\w+])\+\d[\d\s()-]{8,14}\d(?!\d)")),
    ("SNILS", re.compile(r"(?<![\d-])\d{3}[- ]\d{3}[- ]\d{3}[- ]\d{2}(?![\d-])")),  # validated below
    ("INN", re.compile(r"(?<![\d-])(?:\d{12}|\d{10})(?![\d-])")),  # validated below, only with the word ИНН nearby
    ("IP", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
]
# `?token=...` style secret in a URL query.
_URL_SECRET = re.compile(rf"(?i)([?&]{_SECRET_PARAMS}=)[^&\s#\"')>]+")
# `name: value` or `name=value`, the name maybe in Markdown marks (`**Password:** value`), where the name suggests a secret; the value is then judged by `_looks_secret`.
_ASSIGNED = re.compile(
    rf"(?i)(?<![A-Za-zА-Яа-яЁё0-9])(?P<name>{_STRONG_NAME}|{_WEAK_NAME})(?P<sep>(?:[\"']?\s*|(?P<mark>[*_`]{{1,2}})[ \t]*)"
    rf"(?P<op>[:=—–]|(?<=\s)-(?=\s))(?P<mark_after>[*_`]{{1,2}}(?=\s))?\s*[\"']?)"
    r"(?!\*\*\*|\[)(?P<value>[^\s,;\"'<>]{3,})"
)
# True when a whole name is a strong (almost always secret) name.
_STRONG_FULL = re.compile(rf"(?i){_STRONG_NAME}")
# Prose form: "the password is hunter22".
_SPOKEN = re.compile(
    r"(?i)\b(?P<name>password|passwd|pwd|pass(?:word)?\s*phrase|passcode|secret)\s+(?:is|was|=)\s+(?P<value>[^\s,;\"'<>]{4,})"
)
# No sign at all between the name and the value: "sign in with the password `Demo!Pass#1`". Only a value that cannot be a word counts.
_BARE = re.compile(
    r"(?i)(?<![A-Za-zА-Яа-яЁё0-9_-])(?:password|passwd|pwd|passphrase|passcode|парол(?:ь|я|ю|ем|и|ей|ями|ях)?)[*_]{0,2}\s+[(\"'`«“‘]{0,2}"
    r"(?P<value>[^\s,;\"'`«»“”‘’<>()]{6,})"
)
# "Login/password: demo / value": the value after the second slash.
_PAIR = re.compile(rf"(?i)/\s?{_STRONG_NAME}[*_`]{{0,2}}\s*[:=—–-][*_`]{{0,2}}\s*[^\s/|]{{2,64}}\s*/\s*(?P<value>[^\s,;|]{{4,}})")
# A table cell that names a secret, and the longest one that is still a name and not a sentence.
_CELL_NAME = re.compile(rf"(?i)(?<![A-Za-zА-Яа-яЁё0-9])(?:{_STRONG_NAME}|passphrase|passcode|token|токен[а-я]*)(?![A-Za-zА-Яа-яЁё0-9])")
_CELL_NAME_MAX = 40
# What a rule about passwords says with letters and digits: an id, a standard, a version, an amount, a set of characters, a placeholder, a selector, a type.
_RULE_VALUE = re.compile(
    r"(?i)(?-i:[A-Z]{1,8}-\d+)|(?:utf|sha|md|iso|rfc|aes|rsa|tls|ssl|https?|oauth|base|latin|nist|hmac|ascii)[-/]?\d[\d.:/-]*[a-z]?|v?\d+(?:\.\d+)+"
    r"|(?:(?:min|max)[a-z]*[-=:]?)?\d+\+?(?:[-–—]\d+)?[-–—]?(?:(?:char|symbol|digit|letter|byte|bit|day|hour|min|sec|month|year|attempt|time"
    r"|симв|знак|цифр|букв|дн|час|мин|сек|мес|раз|попыт)[a-zа-я()]*)?"
    r"|(?:\w-\w|[^\w\s])+|\$?\{[^}]*\}+|<[^>]*>|\$[A-Z_0-9]+|[#.][a-z][a-z_-]*\d{0,2}|/.*|\w*\[.*|[a-z]+\(\d+\)?"
)
_HASH_NAME = re.compile(r"(?i)(?:argon2|bcrypt|scrypt|pbkdf2|sha-?\d|md5)")
_IN_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+\.\w")
# `Authorization: Bearer/Basic/Token <value>`.
_AUTH_HEADER = re.compile(r"(?i)(\bauthorization\s*[:=]\s*)(?:basic|bearer|token)\s+[A-Za-z0-9._~+/=-]{6,}")
# A bare `Basic <base64>` credential.
_BASIC = re.compile(r"\bBasic\s+(?P<value>[A-Za-z0-9+/]{12,}={0,2})(?![A-Za-z0-9+/=])")
# A code spelled out one character at a time ("d e m o - 0 0 0 0"): ten or more single characters split by single spaces.
_SPELLED = re.compile(r"(?<![\w-])(?:[A-Za-z0-9-] ){9,}[A-Za-z0-9-](?![\w-])")
# Punctuation that makes a value look like a generated secret rather than a word.
_SYMBOLS = re.compile(r"[!@#$%^&*+/=~|\\?]")


def _looks_secret(value: str, strong: bool) -> bool:
    """Whether the text after a name such as `password:` is more likely a secret than a word of the requirement."""
    value = value.rstrip(".)!?")
    letters = any(c.isalpha() for c in value)
    digits = any(c.isdigit() for c in value)
    minimum = 4 if strong else 8
    if len(value) >= 16 and (digits or _SYMBOLS.search(value)):
        return True
    if len(value) < minimum:
        return False
    if letters and (digits or _SYMBOLS.search(value)):
        return True
    return strong and value.isdigit() and len(value) >= 6


def _is_password(value: str) -> bool:
    """Whether a value without any sign before it is surely a password: letters and digits with a special character or mixed case."""
    value = value.rstrip(".!?:*")
    if len(value) < 6 or _HASH_NAME.match(value) or _IN_EMAIL.match(value):
        return False
    if not any(c.isdigit() for c in value) or not any(c.isalpha() for c in value):
        return False
    return bool(re.search(r"[!@#$%^&*]", value)) or (any(c.islower() for c in value) and any(c.isupper() for c in value))


def _secret_in_markup(value: str) -> bool:
    """Whether a value next to a secret name in marks or in a table is a secret. Rules are written there too, so everything that
    looks like a part of a rule stays."""
    value = value.strip("*_`\"'«»“”‘’()").rstrip(".,:;")
    if len(value) < 4 or re.search(r"\s|://", value) or _HASH_NAME.match(value) or _IN_EMAIL.match(value):
        return False
    if value.isdigit():
        return len(value) >= 6
    if _RULE_VALUE.fullmatch(value) or not any(c.isalpha() for c in value):
        return False
    return any(c.isdigit() for c in value) or bool(re.search(r"[!@#$%^&*]", value))


def _table_secrets(text: str) -> list[tuple[int, int]]:
    """Places of the secrets in Markdown tables: the cell after a name (`| Password | value |`) and the cells under a name in the first row."""
    places, columns, inside, offset = [], set(), False, 0
    for line in text.split("\n"):
        if line.lstrip(" \t>").startswith("|"):
            cells = [(m.start(), m.group(0)) for m in re.finditer(r"(?:\\.|[^|\\])+|(?<=\|)(?=\|)", line)]
            names = {n for n, (_, cell) in enumerate(cells) if len(cell.strip()) <= _CELL_NAME_MAX and _CELL_NAME.search(cell)}
            found = False
            for n, (start, cell) in enumerate(cells):
                word = re.fullmatch(r"\s*(\S{1,200})(?:\s+\(.*\))?\s*", cell)  # a remark in brackets may follow the value
                if (n - 1 in names or n in columns) and word and _secret_in_markup(word.group(1)):
                    core = re.search(r"[^*_`].*?(?=[*_`]*$)", word.group(1)).group(0)
                    at = offset + start + word.start(1) + word.group(1).index(core)
                    places.append((at, at + len(core)))
                    found = True
            if not inside:
                columns = set() if found else names
            inside = True
        else:
            columns, inside = set(), False
        offset += len(line) + 1
    return places


def _luhn(digits: str) -> bool:
    """Luhn checksum used by payment card numbers; filters out ordinary long numbers."""
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def _valid_snils(digits: str) -> bool:
    """Checksum test for an 11-digit national insurance number (SNILS)."""
    if len(digits) != 11:
        return False
    total = sum(int(d) * w for d, w in zip(digits[:9], range(9, 0, -1)))
    check = 0 if total in (100, 101) or total % 101 == 100 else total % 101
    return check == int(digits[9:])


def _valid_inn(digits: str) -> bool:
    """Checksum test for a 10- or 12-digit tax number (INN)."""
    def check(nums: str, weights: list[int]) -> int:
        return sum(int(n) * w for n, w in zip(nums, weights)) % 11 % 10

    if len(digits) == 10:
        return check(digits[:9], [2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(digits[9])
    if len(digits) == 12:
        return (
            check(digits[:10], [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(digits[10])
            and check(digits[:11], [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(digits[11])
        )
    return False


def _valid_ip(text: str) -> bool:
    """True when every dotted part is in 0..255 (so version strings such as 1.2.3.999 are left alone)."""
    return all(0 <= int(p) <= 255 for p in text.split("."))


@dataclass
class PiiReport:
    """How many items of each kind were masked (`counts`); holds no masked values."""

    counts: dict[str, int] = field(default_factory=dict)

    def add(self, kind: str) -> None:
        """Count one more masked item of `kind`."""
        self.counts[kind] = self.counts.get(kind, 0) + 1

    @property
    def total(self) -> int:
        """Total number of masked items."""
        return sum(self.counts.values())


def mask_pii(text: str) -> tuple[str, PiiReport]:
    """Replace emails, phones, bank cards, IBANs, IPs, national ids and secrets with `[KIND]` placeholders.

    The text is normalised first (invisible characters removed) so hidden characters cannot split a value.
    Secrets assigned to a name become `name: ***`. Returns (masked text, report)."""
    report = PiiReport()
    text = normalize_text(text)

    def sub_url(m: re.Match[str]) -> str:
        report.add("SECRET")
        return f"{m.group(1)}***"

    def sub_assigned(m: re.Match[str]) -> str:
        strong = bool(_STRONG_FULL.fullmatch(m.group("name")))
        value = m.group("value")
        if not strong and _DATABASE_KEY.search(m.string, max(0, m.start() - 20), m.start()):
            return m.group(0)
        bullet = "\n" in m.string[m.end("name"):m.start("op")] and m.group("op") != ":"  # a list under the heading "Password"
        if m.group("mark") or m.group("mark_after") or bullet:
            if not (_looks_secret(value, strong) and _secret_in_markup(value)):
                return m.group(0)
        elif m.group("op") == "=":
            plain_word = bool(re.fullmatch(r"[A-Za-z_]{1,12}", value)) and not strong
            if plain_word or (not strong and not _looks_secret(value, strong)):
                return m.group(0)
        elif not _looks_secret(value, strong):
            return m.group(0)
        report.add("SECRET")
        return f"{m.group('name')}{m.group('sep')}***"

    def sub_spoken(m: re.Match[str]) -> str:
        if not _looks_secret(m.group("value"), True):
            return m.group(0)
        report.add("SECRET")
        return m.group(0)[: m.start("value") - m.start()] + "***"

    def sub_pair(m: re.Match[str]) -> str:
        if not _secret_in_markup(m.group("value")):
            return m.group(0)
        report.add("SECRET")
        return m.group(0)[: m.start("value") - m.start()] + "***"

    passwords: set[str] = set()

    def sub_bare(m: re.Match[str]) -> str:
        value = m.group("value")
        if not _is_password(value):
            return m.group(0)
        report.add("SECRET")
        passwords.add(value.rstrip(".:"))
        end = value[len(value.rstrip(".:")):]  # the full stop of the sentence stays
        return m.group(0)[: m.start("value") - m.start()] + "***" + end

    def sub_basic(m: re.Match[str]) -> str:
        value = m.group("value")
        if not (any(c.isdigit() for c in value) or "=" in m.group(0) or "+" in value or "/" in value):
            return m.group(0)
        report.add("SECRET")
        return "Basic ***"

    def sub_header(m: re.Match[str]) -> str:
        report.add("SECRET")
        return f"{m.group(1)}***"

    text = _URL_SECRET.sub(sub_url, text)
    text = _AUTH_HEADER.sub(sub_header, text)
    text = _PAIR.sub(sub_pair, text)
    text = _ASSIGNED.sub(sub_assigned, text)
    for start, end in reversed(_table_secrets(text)):
        report.add("SECRET")
        if _is_password(text[start:end]):  # a plain number may stand elsewhere with another meaning
            passwords.add(text[start:end])
        text = f"{text[:start]}***{text[end:]}"
    text = _SPOKEN.sub(sub_spoken, text)
    text = _BARE.sub(sub_bare, text)
    for password in sorted(passwords, key=len, reverse=True):  # the same value repeated without its name
        text = text.replace(password, "***")
    text = _BASIC.sub(sub_basic, text)

    for kind, pattern in _PATTERNS:

        def repl(m: re.Match[str], kind: str = kind) -> str:
            raw = m.group(0)
            if kind == "CARD" and not _luhn(re.sub(r"\D", "", raw)):
                return raw
            if kind == "IP" and not _valid_ip(raw):
                return raw
            if kind == "SNILS" and not _valid_snils(re.sub(r"\D", "", raw)):
                return raw
            if kind == "INN":
                before = m.string[max(0, m.start() - 12) : m.start()].lower()
                if "инн" not in before and "inn" not in before:
                    return raw  # a bare 10/12-digit number is too often an ordinary id
                if not _valid_inn(raw):
                    return raw
            report.add(kind)
            return f"[{kind}]"

        text = pattern.sub(repl, text)

    def sub_spelled(_m: re.Match[str]) -> str:
        report.add("SECRET")
        return "[SECRET]"

    text = _SPELLED.sub(sub_spelled, text)
    return text, report
