"""The shortcuts of a program, learned from its own menus: whenever a menu is open, the keys beside its entries are kept.

So Glide gets quicker in every program it works in, also one it was never told about. Kept on this PC only; names of commands
and their keys, nothing else.
"""
from __future__ import annotations

import json
import os
import re
import threading

import paths

FILE = paths.data("app_keys.json")
MOST = 160  # for each program
KEYS = re.compile(r"(?:(?:ctrl|alt|shift|win)\+)*(?:[a-z0-9]|f\d{1,2}|[-=\[\]\\;',./`]|space|enter|del|delete|ins|insert|home|end|up|down|left|right|tab|esc|backspace|page ?up|page ?down|pgup|pgdn)", re.I)
_lock, _seen = threading.Lock(), {}


def keys_of(name: str, said: str = "", access: str = "") -> tuple[str, str]:
    """(the entry's name, its keys or ""): some programs tell the keys apart, others write them behind the name. access: what
    opens the entry inside the menu ("F"); programs made with Qt put the real shortcut there ("Ctrl+4")."""
    name, _, tail = name.partition("\t")
    said = (said or tail).strip() or (access if re.match(r"(?:ctrl|alt|shift)\+\S|f\d", access, re.I) and "," not in access else "")
    if not said and (m := re.fullmatch(rf"(.*\S)\s+((?:ctrl|alt|shift)\+\S+|f\d{{1,2}})", name, re.I)):
        name, said = m[1], m[2]
    said = re.sub(r"\s*\+\s*", "+", said).lower().replace("control", "ctrl").replace("page ", "page")
    return " ".join(name.split()), said if KEYS.fullmatch(said) else ""


def _all() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def learn(app: str, found: dict[str, str]) -> None:
    """Keep {name of the command: keys} for a program."""
    app = (app or "").lower().strip()
    # alt and one letter opens a menu, that is no command
    found = {n.rstrip(". …")[:50]: k for n, k in found.items() if k and 1 < len(n) < 60 and not re.fullmatch(r"alt\+[a-z]", k)}
    if not app or not found or found.items() <= _seen.get(app, {}).items():
        return
    with _lock:
        data = _all()
        mine = {**data.get(app, {}), **found}
        data[app] = dict(list(mine.items())[-MOST:])
        _seen[app] = dict(data[app])
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            new = FILE.with_suffix(".new")
            new.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(new, FILE)
        except OSError:
            pass


def of(app: str, goal: str, most: int = 24) -> str:
    """The known shortcuts of a program as one line, those that fit the goal first; "" when nothing is known."""
    app = (app or "").lower().strip()
    if app not in _seen:
        _seen[app] = _all().get(app, {})
    words = {w[:5] for w in re.findall(r"[a-z]{3,}", goal.lower())}
    rows = sorted(_seen[app].items(), key=lambda x: -len(words & {w[:5] for w in re.findall(r"[a-z]{3,}", x[0].lower())}))
    return ", ".join(f"{name} = {keys}" for name, keys in rows[:most])
