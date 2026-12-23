"""Buttons that are only a drawing. Most apps give them a hidden name; for one without any, a model looks at the picture once, and
its place in that app is remembered here, so the same words press it at once the next time. Kept on this PC only."""
from __future__ import annotations

import json
import re

import paths

FILE = "icons.json"
MOST = 400
_ICON = re.compile(r"(\d+) \[\w+\] \(icon at (\d+) (\d+)\)")
_NAMED = re.compile(r"\d+ \[(?:button|on|off)\] ~?([^(\n].*)")
NEAR = 25  # of 1000: how far a remembered icon may have moved


def _load() -> dict:
    try:
        got = json.loads(paths.data(FILE).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(all_: dict) -> None:
    try:
        paths.data(FILE).write_text(json.dumps(dict(list(all_.items())[-MOST:]), ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass  # only a shortcut: without it the model looks again


def _names(screen: str) -> set[str]:
    return {x.strip().lower() for x in _NAMED.findall(screen)}


def at(screen: str, act: dict) -> tuple[int, int] | None:
    """The place of the nameless icon this tap means, by its number or by its position; None for anything else."""
    for n, x, y in _ICON.findall(screen):
        if act.get("n") is not None and str(act["n"]) == n:
            return int(x), int(y)
        try:
            if act.get("n") is None and abs(float(act["x"]) - int(x)) <= NEAR and abs(float(act["y"]) - int(y)) <= NEAR:
                return int(x), int(y)
        except (KeyError, TypeError, ValueError):
            pass
    return None


def learn(pkg: str, said: str, place: tuple[int, int], screen: str) -> None:
    """Remember which icon these words meant in this app, and what else was on the screen."""
    if pkg and said:
        all_ = _load()
        all_.pop(f"{pkg}|{said}", None)
        _save({**all_, f"{pkg}|{said}": {"at": list(place), "with": sorted(_names(screen))[:40]}})


def forget(pkg: str, said: str) -> None:
    all_ = _load()
    if all_.pop(f"{pkg}|{said}", None):
        _save(all_)


def find(pkg: str, said: str, screen: str) -> dict | None:
    """The tap for words that were learned on this same page of the app, or None."""
    known = _load().get(f"{pkg}|{said}") if said else None
    if not known:
        return None
    then, now = set(known["with"]), _names(screen)
    if then and len(then & now) < 0.6 * len(then):
        return None  # another page: the same place may be another button there
    x0, y0 = known["at"]
    hit = [n for n, x, y in _ICON.findall(screen) if abs(int(x) - x0) <= NEAR and abs(int(y) - y0) <= NEAR]
    return {"action": "tap", "n": int(hit[0]), "label": said} if len(hit) == 1 else None
