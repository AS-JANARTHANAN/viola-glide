"""Is there a newer Viola? Looked up only when the user asks: "check for Viola updates".

One request to GitHub's public list of releases, without cookies, a sign-in or anything about this PC. Nothing is downloaded or
installed: the answer names the version and the page, and the user decides.
"""
from __future__ import annotations

import re

VERSION = "0.1.0-beta.2"
REPO = "AS-JANARTHANAN/viola-glide"  # "owner/name" of the public repository
_ASKED = re.compile(r"(?:please |viola |glide )*(?:(?:check|look) for (?:a )?(?:new |newer )?(?:viola|glide)(?:'s)? (?:updates?|versions?)|(?:check for updates?|new version) (?:for|of) (?:viola|glide)|"
                    r"update (?:viola|glide|yourself)|is there (?:a|an) (?:new version|newer version|update) (?:of|for) (?:viola|glide|you)|(?:which|what) version (?:are you|is this|of viola is this))", re.I)


def asked(text: str) -> bool:
    return bool(_ASKED.fullmatch(" ".join(str(text or "").split()).strip(" .!?")))


def order(version: str) -> tuple | None:
    """A version as something that can be compared: 0.2.0 comes after 0.2.0-beta.3, which comes after 0.2.0-beta.2. None: no version."""
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([0-9A-Za-z.]{1,40}))?", str(version or "").strip())
    if not m:
        return None
    before = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in m[4].split(".")) if m[4] else ()
    return int(m[1]), int(m[2]), int(m[3]), not m[4], before


def newest(releases: object) -> str:
    """The highest version in GitHub's list, without drafts; "" when there is none."""
    tags = [r["tag_name"] for r in releases if isinstance(r, dict) and not r.get("draft") and order(r.get("tag_name"))] if isinstance(releases, list) else []
    return max(tags, key=order, default="")


def fetch() -> object:
    import httpx

    r = httpx.get(f"https://api.github.com/repos/{REPO}/releases?per_page=10", timeout=6, follow_redirects=False,
                  headers={"Accept": "application/vnd.github+json", "User-Agent": "viola-update-check"})
    r.raise_for_status()
    return r.json()


def answer(look=None) -> str:
    """What to tell the user. look: another way to get the list (tests)."""
    mine = f"This is Viola {VERSION}."
    if not REPO and look is None:
        return f"{mine} There is no public page to compare it with yet."
    try:
        tag = newest((look or fetch)())
    except Exception as e:  # noqa: BLE001 - offline, blocked or changed: all the same to the user
        print(f"[updates] {type(e).__name__}", flush=True)
        return f"{mine} I couldn't reach GitHub to look for a newer one."
    if tag and order(tag) > order(VERSION):
        return f"Viola {tag.lstrip('v')} is there; you have {VERSION}. Get it from https://github.com/{REPO}/releases and run the setup. Your chats and keys stay."
    return f"{mine} That is the newest one."
