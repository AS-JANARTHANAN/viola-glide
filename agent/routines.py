"""Routines: the commands of this session saved under a name, and done again one after another when the user says so.

"Save this as a routine called morning" - "run morning" - "show my routines" - "forget the routine morning".

What is kept are the user's own sentences, never clicks or positions: every step looks at the screen again and passes the same
checks as the first time, so sending or deleting is asked every time. Kept on this PC only.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Callable

import guard
import paths

FILE = "routines.json"
MOST, STEPS, LONG = 40, 12, 400
STEP_SECONDS = 900  # one step that takes longer than this ends the routine
NUMBERS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_lock = threading.Lock()
_given: dict[tuple, list[str]] = {}  # the commands of each session: (device, chat) -> sentences
_running: dict[str, threading.Event] = {}  # device -> set to end the routine that runs there

_LEAD = r"(?:please |now |ok(?:ay)? |viola |glide )*"
_SAVE = re.compile(_LEAD + r"(?:save|remember|keep) (?:(?:this|that|these|it|everything)|(?:the |my )?last (?:(?P<n>\w+) )?(?:steps?|commands?|tasks?))"
                   r"(?: (?:steps|commands|tasks))? (?:as|in|into) (?:(?:a |the |my )?(?:new )?routine(?: (?:called|named|as))? (?P<a>.+)|(?:a |the |my )?(?P<b>.+?) routine)", re.I)
_RUN = re.compile(_LEAD + r"(?:run|start|do|play|use|repeat) (?:(?:the |my )?routine (?P<a>.+)|(?:the |my )?(?P<b>.+?) routine)(?: (?:again|now|please))?", re.I)
_RUN_SHORT = re.compile(_LEAD + r"run (?:the |my )?(?P<a>.+?)(?: (?:again|now|please))?", re.I)
_FORGET = re.compile(_LEAD + r"(?:forget|delete|remove) (?:(?:the |my )?routine (?P<a>.+)|(?:the |my )?(?P<b>.+?) routine)", re.I)
_LIST = re.compile(_LEAD + r"(?:show|list|what are|tell me|open)?(?: me)?(?: all)?(?: of)? ?(?:the |my )?(?:saved )?routines", re.I)


def _plain(text: str) -> str:
    return " ".join(str(text or "").split()).strip(" .!?,\"'\u201c\u201d")


def name_of(text: str) -> str:
    """A name as it is compared: small letters, no signs."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def saved() -> dict[str, dict]:
    """Every routine: name -> {"steps": [...], "device": "laptop" or "phone"}. A damaged file counts as none."""
    try:
        got = json.loads(paths.data(FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    good = {}
    for name, r in got.items() if isinstance(got, dict) else ():
        steps = r.get("steps") if isinstance(r, dict) else None
        if isinstance(steps, list) and steps and all(isinstance(s, str) and s.strip() for s in steps):
            good[name] = {"steps": steps[:STEPS], "device": "phone" if r.get("device") == "phone" else "laptop"}
    return good


def _write(all_: dict) -> None:
    file = paths.data(FILE)
    tmp = file.with_suffix(".new")
    tmp.write_text(json.dumps(all_, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, file)


def heard(device: str, chat: str | None, goal: str) -> None:
    """Remember a command of this session, so that it can be saved later."""
    goal = _plain(goal)
    if goal and not re.fullmatch(r"(?:stop|undo.*|redo.*|continue|pause|cancel|again)", goal, re.I):
        with _lock:
            rows = _given.setdefault((device, chat or ""), [])
            rows.append(goal)
            del rows[:-STEPS]
            for old in list(_given)[:-20]:
                del _given[old]


def _save(device: str, chat: str | None, m: re.Match) -> str:
    with _lock:  # said in the chat window, "this" is what the last Glide session on this device did
        steps = list(_given.get((device, chat or "")) or next((rows for (d, _c), rows in reversed(_given.items()) if d == device), ()))
    name = name_of(m["a"] or m["b"])
    if m["n"]:
        n = int(m["n"]) if m["n"].isdigit() else NUMBERS.get(m["n"].lower(), 0)
        steps = steps[-n:] if n else []
    elif re.search(r"\blast (?:step|command|task)\b", m[0], re.I):
        steps = steps[-1:]
    if not steps:
        return "There is nothing to save yet. Give me the commands first, then say \u201csave this as a routine called \u2026\u201d."
    if not name or len(name) > 40 or len(name.split()) > 5:
        return "Please give it a short name, for example \u201csave this as a routine called morning\u201d."
    if any(len(s) > LONG or guard.clean(s) != s or re.search(r"\d{9,}", s) for s in steps):
        return "I didn't save that: one of the commands holds a password, a key or a long number. Those are never kept."
    with _lock:
        all_ = saved()
        if name not in all_ and len(all_) >= MOST:
            return f"There are {MOST} routines already. Say \u201cforget the routine \u2026\u201d for one you don't need."
        again = name in all_
        all_[name] = {"steps": steps, "device": device}
        _write(all_)
    return f"{'Saved again' if again else 'Saved'}. \u201cRun {name}\u201d does: " + "; ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))


def meant(text: str) -> tuple[str, object] | None:
    """What a sentence asks of the routines: ("save", match), ("run", name), ("forget", name), ("list", None), or None: not about
    routines. A name nobody saved is no routine, so "run the tests" stays an ordinary task."""
    said = _plain(text)
    if m := _SAVE.fullmatch(said):
        return "save", m
    if _LIST.fullmatch(said):
        return "list", None
    names = saved()
    for kind, rx in (("forget", _FORGET), ("run", _RUN), ("run", _RUN_SHORT)):
        if (m := rx.fullmatch(said)) and (name := name_of(m["a"] or m.groupdict().get("b") or "")) in names:
            return kind, name
    if (name := name_of(said).removesuffix(" routine")) in names and said.lower().endswith("routine"):
        return "run", name
    return None


def answer(device: str, chat: str | None, text: str, begin: Callable[[str], object]) -> str | None:
    """Do what a sentence asks of the routines and say so; None when it isn't about them.
    begin(sentence) starts one step and returns its job, or a text when it couldn't start."""
    got = meant(text)
    if not got:
        return None
    kind, what = got
    if kind == "save":
        return _save(device, chat, what)
    if kind == "list":
        all_ = saved()
        return "Your routines: " + "; ".join(f"{n} ({len(r['steps'])} step{'s' * (len(r['steps']) > 1)}, {r['device']})" for n, r in all_.items()) + "." if all_ \
            else "You have no routines yet. Do something with me, then say \u201csave this as a routine called \u2026\u201d."
    if kind == "forget":
        with _lock:
            all_ = saved()
            all_.pop(what, None)
            _write(all_)
        return f"Forgot the routine \u201c{what}\u201d."
    r = saved()[what]
    if r["device"] != device:
        return f"\u201c{what}\u201d was saved on your {'phone' if r['device'] == 'phone' else 'PC'}. Say it there."
    with _lock:
        if device in _running:
            return "A routine is still running. Say stop first."
        over = _running[device] = threading.Event()
    threading.Thread(target=_run, args=(device, what, r["steps"], begin, over), daemon=True, name="routine").start()
    return f"Running \u201c{what}\u201d, {len(r['steps'])} step{'s' * (len(r['steps']) > 1)}."


def _run(device: str, name: str, steps: list[str], begin: Callable, over: threading.Event) -> None:
    """One step after another; the first that fails or is stopped ends it."""
    from screen_agent import FAILED

    why = ""
    try:
        for i, step in enumerate(steps, 1):
            if over.is_set():
                why = "stopped"
                break
            job = begin(step)
            end = time.time() + STEP_SECONDS
            while not isinstance(job, str) and not (job.result or job.over or over.is_set()) and time.time() < end:
                time.sleep(0.05)
            if isinstance(job, str) or over.is_set() or job.over or not job.result or FAILED.search(job.result):
                why = f"ended at step {i} of {len(steps)}"
                break
    finally:
        with _lock:
            if _running.get(device) is over:
                del _running[device]
        print(f"[routine] {name} on the {device}: {why or 'all steps done'}", flush=True)


def halt(device: str = "") -> None:
    """The user said stop, or Glide closed: no further step begins."""
    with _lock:
        for d, over in _running.items():
            if not device or d == device:
                over.set()
