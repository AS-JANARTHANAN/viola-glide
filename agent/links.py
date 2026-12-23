"""Which web addresses Glide opens. No request is made here, only the address itself is read.

Refused are other kinds of links (file:, javascript:, an app's own), an address that hides where it goes ("https://bank.example@evil.example"),
and one with invisible or broken characters. "example.com/page" becomes https.
"""
from __future__ import annotations

import re
from urllib.parse import quote, unquote, urlsplit

_BARE = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?::\d{1,5})?(?:[/?#].*)?", re.I | re.ASCII)
_FILE = re.compile(r"\.(?:exe|msi|bat|cmd|ps1|txt|md|pdf|docx?|xlsx?|pptx?|csv|jpe?g|png|mp[34]|mov|blend|zip|py|json|apk|app)$", re.I)
LONG = 4000


def checked(url: str) -> tuple[str, str]:
    """(the address to open, "") or ("", why it isn't opened)."""
    url = str(url or "").strip()
    if not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) and _BARE.fullmatch(url) and not _FILE.search(re.split(r"[/?#]", url)[0]):
        url = "https://" + url
    if not re.match(r"https?://", url, re.I):
        return "", "Only web links."
    if len(url) > LONG or not url.isprintable() or not unquote(url).replace("\n", " ").replace("\t", " ").replace("\r", " ").isprintable():
        return "", "Refused: this link has hidden characters in it."
    url = quote(url, safe="%/:=&?~#+!$,;'@()*[]|.-_") if re.search(r'[\s"<>\\^`{}]', url) else url  # a search written with plain spaces
    try:
        at = urlsplit(url)
        port = at.port
    except ValueError:
        return "", "Refused: this isn't a proper web address."
    if "@" in at.netloc or "%" in at.netloc:
        return "", "Refused: this link hides where it really goes."
    if not at.hostname or port == 0 or at.netloc.endswith(":") or ".." in at.hostname:
        return "", "Refused: this isn't a proper web address."
    return url, ""
