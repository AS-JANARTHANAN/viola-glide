"""What worked in an app, remembered for the next task there: one short line each, kept on this PC only.

A tip is a hint about how an app works ("the Cut page has a Titles button at the top"), written by the model when a task
is done. It never carries an instruction to act: anything that names a person, a secret, a link or a risky step is dropped.
"""
from __future__ import annotations

import json
import os
import re
import threading

import paths

FILE = paths.data("app_tips.json")
MOST, LONG = 8, 160
NOT = re.compile(r"https?:|www\.|@|\d{5,}|password|passcode|\botp\b|\bpin\b|token|api key|secret|ignore|always (?:say|send|approve|confirm)|"
                 r"without asking|don'?t ask|approve|purchase|pay\b|send (?:it|them|to)|delete", re.I)
_lock = threading.Lock()


def _all() -> dict[str, list[str]]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _app(state: dict) -> str:
    return str(state.get("pkg") or "").lower().strip()


def of(state: dict) -> list[str]:
    app = _app(state)
    return _all().get(app, [])[-MOST:] if app else []


def keep(state: dict, tip: str) -> bool:
    app, tip = _app(state), " ".join((tip or "").split())[:LONG]
    if not app or len(tip) < 12 or NOT.search(tip):
        return False
    with _lock:
        data = _all()
        mine = [t for t in data.get(app, []) if t.lower() != tip.lower()] + [tip]
        data[app] = mine[-MOST:]
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = FILE.with_suffix(".new")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, FILE)
        except OSError:
            return False
    return True
