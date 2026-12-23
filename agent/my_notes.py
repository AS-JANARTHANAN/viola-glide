"""The user's own notes for one app: "remember for Blender: I like dark scenes". Glide's model reads them only while that app is in front.

"Show my notes" - "forget my notes for Blender". They say how the user wants things done; they can't switch off a question
(those checks are code, not words), and nothing secret is kept. app_tips.py is the other half: what the model found out itself.
"""
from __future__ import annotations

import json
import os
import re
import threading

import guard
import paths
import phone_quick

FILE = "my_notes.json"
APPS, MOST, LONG = 40, 6, 200
_lock = threading.Lock()
_LEAD = r"(?:please |now |ok(?:ay)? |viola |glide )*"
_APP = r"(?P<app>[\w.+-]+(?: [\w.+-]+){0,2}?)"
_ADD = re.compile(_LEAD + rf"(?:remember|note|keep in mind)(?: this)? (?:for|in) {_APP}(?:\s*[:,]\s*(?:that )?|\s+(?=(?:always|never|I|my|that)\b)(?:that )?)(?P<note>.+)", re.I)
_FORGET = re.compile(_LEAD + rf"(?:forget|delete|remove) (?:all )?my notes (?:for|about) {_APP}", re.I)
_LIST = re.compile(_LEAD + rf"(?:show|list|what are|tell me)(?: me)? (?:all )?my notes(?: (?:for|about) {_APP})?", re.I)
_NOT = re.compile(r"https?:|www\.|password|passcode|\botp\b|\bpin\b|\bcvv\b|\d{9,}|without asking|don'?t ask|never ask|skip (?:the )?(?:question|confirm)|always (?:confirm|approve|allow|say yes)", re.I)


def _all() -> dict[str, list[str]]:
    try:
        got = json.loads(paths.data(FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(a): [str(n) for n in notes][:MOST] for a, notes in got.items() if isinstance(notes, list)} if isinstance(got, dict) else {}


def _write(all_: dict) -> None:
    file = paths.data(FILE)
    tmp = file.with_suffix(".new")
    tmp.write_text(json.dumps(all_, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, file)


def answer(text: str) -> str | None:
    """Keep, show or forget notes when a sentence asks for that, and say so; None when it is something else."""
    said = " ".join(str(text or "").split()).strip(" .!")
    if m := _ADD.fullmatch(said):
        app, note = m["app"].lower(), m["note"].strip()
        if len(note) > LONG or _NOT.search(note) or guard.clean(note) != note:
            return "I can't keep that as a note. It has to be short, without passwords or links, and it can't switch off my questions."
        with _lock:
            all_ = _all()
            if app not in all_ and len(all_) >= APPS:
                return f"There are notes for {APPS} apps already. Say \u201cforget my notes for \u2026\u201d first."
            all_[app] = ([n for n in all_.get(app, []) if n.lower() != note.lower()] + [note])[-MOST:]
            _write(all_)
        return f"Noted for {m['app']}: {note}"
    if m := _FORGET.fullmatch(said):
        with _lock:
            all_ = _all()
            if all_.pop(m["app"].lower(), None) is None:
                return f"There are no notes for {m['app']}."
            _write(all_)
        return f"Forgot the notes for {m['app']}."
    if m := _LIST.fullmatch(said):
        all_ = _all()
        if m["app"]:
            all_ = {a: n for a, n in all_.items() if a == m["app"].lower()}
        return "Your notes. " + " ".join(f"{a}: {'; '.join(n)}." for a, n in all_.items()) if all_ \
            else "There are no notes yet. Say for example \u201cremember for Blender: I like dark scenes\u201d."
    return None


def about(text: str) -> bool:
    """Is this sentence about the notes?"""
    said = " ".join(str(text or "").split()).strip(" .!")
    return any(rx.fullmatch(said) for rx in (_ADD, _FORGET, _LIST))


def of(state: dict) -> list[str]:
    """The notes for the program in front: by its file name, or by the name Viola calls it."""
    all_ = _all()
    if not all_:
        return []
    pkg = str(state.get("pkg") or "").lower()
    window = next((ln for ln in str(state.get("screen") or "").splitlines() if ln.startswith("Window:")), "").split(" - behind ")[0]
    called = {re.sub(r"[^\w ]", " ", n).lower().strip() for n in re.findall(r"\(([^()]+)\)", window)[-1:]} | {phone_quick.EDITORS.get(pkg, "").lower()} - {""}
    parts = set(re.split(r"[^a-z0-9]+", pkg.removesuffix(".exe"))) - {"com", "org", "app", "android"}
    found = []
    for app, notes in all_.items():
        last = app.split()[-1]  # "DaVinci Resolve" is resolve.exe, "Chrome" is Google Chrome
        if app in parts or last in parts and len(last) > 3 or any(app == c or c.endswith(" " + app) for c in called):
            found += notes
    return found[:MOST]


def line(state: dict) -> str:
    """The same as a line for the model, or ""."""
    notes = of(state)
    return f"The user's own wishes for this app: {'; '.join(notes)}\n" if notes else ""
