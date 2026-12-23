"""What the user said yes to for longer than once: "for this chat" (kept in memory) or "always" (kept on this PC, removable in Settings).

Only two kinds of question can be remembered: working in a program that is see-only otherwise, and pressing a harmless
button such as Export or Save in one program or on one site. Sending, posting, deleting, installing and buying are asked every time.
"""
import json
import re

import paths

FILE = "allowed.json"
_HARMLESS = re.compile(r"^\W*(?:save(?: as| all| a copy| project| file)?|export(?: \w+){0,2}|render(?: all| image| animation| \w+)?|deliver|add to render queue|start render|apply|import(?: \w+)?|create)\W*$", re.I)
_EVERY_TIME = re.compile(r"\b(?:send|post|publish|share|upload|delet\w*|remov\w*|eras\w*|discard|overwrit\w*|replac\w*|buy|pay\w*|purchase|order|checkout|install\w*|uninstall\w*|password|sign|log ?in|submit"
                         r"|accept|agree|transfer|reset|format|account|key|token)\b|அனுப்ப|அழி|நீக்க", re.I)
_chats: dict[str, set[str]] = {}


def work_in(app: str) -> str:
    """The key for working in a program, "" for "every program": that one is never remembered."""
    app = " ".join((app or "").lower().replace(".exe", "").split())
    try:
        from laptop_screen import UNLOCK_ALIASES, UNLOCKABLE
        app = UNLOCK_ALIASES.get(app, app)  # "VS Code" and "visual studio code" are one program: a yes counts for both
        app = next((name for name, exes in UNLOCKABLE.items() if f"{app.replace(' ', '')}.exe" in exes), app)
    except (ImportError, AttributeError, OSError):  # the brain runs on another system than the laptop
        pass
    return "" if app in ("", "all", "everything", "every app") else f"work in {app}"


def press(label: str, summary: str, pkg: str, page: str = "") -> str:
    """The key for one harmless button in one program (in a browser: on one site), "" when it must be asked every time."""
    label = " ".join((label or "").split())
    if not pkg or not _HARMLESS.match(label) or _EVERY_TIME.search(f"{label} {summary}"):
        return ""
    site = re.sub(r"^https?://(?:www\.)?", "", page or "").split("/")[0].lower()
    return f"press {label.lower().strip(' .…')} in {pkg.lower().replace('.exe', '')}" + (f" on {site}" if site else "")


def always() -> list[str]:
    """Everything that is always allowed."""
    try:
        got = json.loads(paths.data(FILE).read_text(encoding="utf-8"))
        return [x for x in got if isinstance(x, str)] if isinstance(got, list) else []
    except (OSError, ValueError):
        return []


def _save(keys: list[str]) -> None:
    paths.data(FILE).write_text(json.dumps(sorted(set(keys))), encoding="utf-8")


def has(key: str, chat: str | None) -> bool:
    """Was this allowed already, for this chat or always?"""
    return bool(key) and (key in _chats.get(chat or "", ()) or key in always())


def keep(key: str, scope: str, chat: str | None) -> None:
    """Remember a yes: scope "chat" or "always"; anything else counts once."""
    if key and scope == "chat":
        _chats.setdefault(chat or "", set()).add(key)
    elif key and scope == "always":
        _save([*always(), key])


def forget(key: str) -> list[str]:
    """Take an "always" back (also for the chats that are open), and return what is left."""
    for keys in _chats.values():
        keys.discard(key)
    _save([k for k in always() if k != key])
    return always()
