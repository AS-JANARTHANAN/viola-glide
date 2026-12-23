"""Keys, tokens and passwords out of a text, before it is written down, shown or sent to a model.

Two kinds are hidden: what looks like a secret (the shapes the providers use, "password: ...", a login inside a link, the signature of
a signed link), and the values this program itself uses as keys, whatever they look like. The rest of a message stays readable, so an
error still says what went wrong. An account's own number (Groq names it in every "limit reached") is no key, but it is nobody else's
business either.
"""
from __future__ import annotations

import os
import re

HIDDEN = "[hidden]"
MOST = 200_000  # letters looked at; a longer text is cut there, so that nothing unread slips through
SHORTEST = 12  # a shorter value is no key, and hiding it would take ordinary words away

_KEYS = (r"sk-[\w-]{12,}|AIza[\w-]{20,}|gsk_\w{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|xox[abeoprs]-[\w-]{10,}|xapp-[\w-]{10,}|AKIA[0-9A-Z]{12,}|"
         r"hf_\w{20,}|vck_[\w-]{16,}|ya29\.[\w-]{16,}|eyJ[\w-]{10,}\.[\w-]{10,}(?:\.[\w-]{6,})?")
_NAMES = r"password|passwd|passcode|secret|token|api[_-]?key|pwd|accountkey|sharedaccesskey|sharedaccesssignature|signature"
RULES = tuple((re.compile(rx, flags), instead) for rx, flags, instead in (
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S, HIDDEN),
    (rf"\b(?:{_KEYS})", re.I, HIDDEN),
    (r"\borg[_-](?=\w*\d)\w{12,}", re.I, HIDDEN),
    (r"https://objectstorage\.\S+/p/\S+", re.I, HIDDEN),
    (r"\b(bearer|basic) +(?=\S*\d)[\w.~+/=-]{12,}", re.I, rf"\1 {HIDDEN}"),
    # any other way to sign in: the word after "Authorization:" may be the scheme or the key itself, so all of it goes
    (r"(\bauthorization[\"']?\s*[=:]\s*[\"']?)(?!(?:bearer|basic) )[^\r\n\"']{6,}", re.I, rf"\1{HIDDEN}"),
    (r"([?&](?:key|api_?key|token|access_token|refresh_token|code|secret|password|sig|signature|x-(?:amz|goog)-(?:signature|credential|security-token))=)[^&\s\"']+", re.I, rf"\1{HIDDEN}"),
    (r"(://)[^/\s:@]+:(?!\d{1,5}[/?#])\S+@", 0, rf"\1{HIDDEN}@"),
    (rf"((?:{_NAMES})[\"']?\s*[=:]\s*[\"']?)(?!\[hidden\])[^\s\"',;}}]+", re.I, rf"\1{HIDDEN}"),
))
# None of the rules can match a text without one of these: most names on a screen are done after this one look
_HINT = re.compile(rf"sk-|AIza|gsk_|gh[pousr]_|github_pat|glpat|xox|xapp-|AKIA|hf_|vck_|ya29|eyJ|PRIVATE KEY|\borg[_-]|objectstorage|bearer|basic|authorization|[?&][\w-]+=|://|{_NAMES}", re.I)
_KEY_NAMES = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")


def own() -> list[str]:
    """The keys this program uses, the longest first: a short one may be the beginning of a long one."""
    return sorted({v for n in os.environ if n.upper().endswith(_KEY_NAMES) and len(v := os.environ.get(n, "")) >= SHORTEST}, key=len, reverse=True)


def clean(text: str) -> str:
    """The text without anything secret."""
    text = str(text or "")[:MOST]
    for value in own():
        text = text.replace(value, HIDDEN)
    if not _HINT.search(text):
        return text
    for rx, instead in RULES:
        text = rx.sub(instead, text)
    return text
