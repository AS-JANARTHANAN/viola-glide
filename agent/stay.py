"""One app only: "stay in Blender" keeps Glide inside that app until "use all apps", or until Glide is closed (on the phone: after half an
hour without a step).

Kept by code, not by a wish in a prompt: other windows are neither read nor touched, and nothing else is opened. laptop_screen.verdict()
asks here for every window of the PC; for the phone it is asked before every step that is sent.
"""
from __future__ import annotations

import re
import threading
import time

REST = 1800.0  # seconds after which the phone is free again: a task of tomorrow must not run into a wish of today
HERE = "this app"
SHARED = "applicationframehost.exe"  # every Store app runs in this one: there the title has to fit as well
_KNOWN = {"edits": "com.instagram.basel", "capcut": "com.lemon.lvoverseas", "inshot": "com.camerasideas.instashot", "snapseed": "com.niksoftware.snapseed",
          "instagram": "com.instagram.android", "youtube": "com.google.android.youtube", "chrome": "com.android.chrome", "whatsapp": "com.whatsapp"}
# What Android itself puts over an app for a moment: choosing a file or a photo belongs to the app's own work
_PICKERS = re.compile(r"documentsui|photopicker|providers\.media|android\.gallery3d|miui\.gallery|sec\.android\.gallery3d")
_only: dict[str, tuple[str, frozenset]] = {}  # device -> (name, programs or packages)
_front: dict[str, str] = {}  # device -> what was in front when it last answered
_used = {"phone": 0.0}  # when it last asked
_lock = threading.Lock()

_LEAD = r"(?:please |now |ok(?:ay)? |viola |glide |from now on |and )*"
_NAME = r"(?P<app>(?:this|here)(?: (?:app|program|window))?|[\w.+-]+(?: [\w.+-]+){0,3}?)"
_TAIL = r"(?: (?:app|program|only|please|now|until i say so|for now))*"
_IN = (re.compile(_LEAD + rf"(?:stay|remain|work|keep)(?: only| just)? (?:in|inside|within) {_NAME}{_TAIL}", re.I),
       re.compile(_LEAD + rf"(?:only|just) (?:use|work in|work with|control|touch) {_NAME}{_TAIL}", re.I),
       re.compile(_LEAD + rf"(?:use|control|touch) (?:only|just|nothing but) {_NAME}{_TAIL}", re.I),
       re.compile(_LEAD + rf"(?:don'?t|do not|never) (?:leave|go out of) {_NAME}{_TAIL}", re.I),
       re.compile(_LEAD + r"stay (?P<app>here)", re.I))
_FREE = re.compile(_LEAD + r"(?:(?:you (?:can|may) )?(?:use|control|touch) (?:all|any|every|the other|other)(?: of)?(?: the| my)? (?:apps?|programs?)(?: again| now)*"
                   r"|(?:all|any|other) (?:apps|programs)(?: are| is)? (?:ok|okay|fine|allowed)(?: again| now)*|you (?:can|may) leave(?: .{1,30})?|(?:stop|don'?t) stay(?:ing)?(?: (?:in|here).{0,30})?)", re.I)


def asked(text: str) -> tuple[str, str] | None:
    """("in", "blender"), ("free", "") or None: the sentence is about something else."""
    said = " ".join(str(text or "").split()).strip(" .!")
    if _FREE.fullmatch(said):
        return "free", ""
    if m := next((m for rx in _IN if (m := rx.fullmatch(said))), None):
        name = m["app"].lower()
        return "in", HERE if re.match(r"(?:this|here)\b", name) else re.sub(r"^(?:the|my) ", "", name)
    return None


def keep(device: str, name: str, programs) -> None:
    """From now on only this app. programs: its .exe names on the PC, its package on the phone."""
    with _lock:
        _used["phone"] = time.time()
        _only[device] = (name, frozenset(p.lower() for p in programs if p))


def free(device: str = "") -> bool:
    """Every app may be used again. Was it kept to one?"""
    with _lock:
        had = [d for d in _only if not device or d == device]
        for d in had:
            del _only[d]
        return bool(had)


def where(device: str) -> str:
    """The app it is kept in, "" when there is none."""
    if device == "phone" and device in _only:
        if time.time() - _used["phone"] > REST:
            free("phone")
        _used["phone"] = time.time()
    return _only[device][0] if device in _only else ""


def programs(device: str) -> frozenset:
    return _only[device][1] if device in _only else frozenset()


def outside(device: str, program: str, title: str = "") -> bool:
    """Is this window or package another app than the one it is kept in?"""
    got = _only.get(device)
    if not got or not program:
        return bool(got) and device == "laptop"  # a window that names no program is not the one that was meant
    name, mine = got
    program = program.lower()
    if device == "phone" and _PICKERS.search(program):
        return False
    return program not in mine or program == SHARED and name.lower() not in (title or "").lower()


def why(device: str) -> str:
    return f"you told me to stay in {where(device)}. Say \u201cuse all apps\u201d to change that"


def seen(package: str) -> None:
    """What the phone has in front."""
    if package:
        _front["phone"] = package


def refuse(cmd: dict) -> str:
    """Why this step must not go to the phone, "" when it may. Reading is let through, so that it can find its way back."""
    if "phone" not in _only:
        return ""
    kind, (name, mine) = cmd.get("action"), _only["phone"]
    if kind == "open_app":
        app = str(cmd.get("app") or "").lower()
        return "" if app == name.lower() or _KNOWN.get(app) in mine else f"Refused: {why('phone')}."
    if kind in ("open_url", "screen_start"):
        return f"Refused: {why('phone')}."
    if kind in ("read", "wait", "end", "say", "halt", "mode"):
        return ""
    return f"Refused: {why('phone')}." if outside("phone", _front.get("phone", "")) else ""


def _phone_app(name: str) -> tuple[str, str]:
    """(name, package) on the phone; the package is "" when it isn't certain which one is meant."""
    front = _front.get("phone", "")
    if name == HERE:
        return next((n.title() for n, p in _KNOWN.items() if p == front), HERE), "" if re.search(r"launcher|\bhome\b|trebuchet|systemui", front) else front
    if name in _KNOWN:
        return name.title(), _KNOWN[name]
    return name.title(), front if name.replace(" ", "") in front.replace(".", " ").split() else ""


def answer(device: str, text: str, find=None) -> str | None:
    """Do what the sentence asks and say so; None when it is about something else. find(name) -> (name, programs) on the PC."""
    got = asked(text)
    if not got:
        return None
    if got[0] == "free":
        return "I may use all apps again." if free(device) else "I wasn't kept to one app."
    if device == "phone":
        name, package = _phone_app(got[1])
        programs = {package} if package else ()
    else:
        name, programs = find(got[1]) if find else (got[1], ())
    if not programs:
        return None if got[1] != HERE and re.search(r"\b(?:the|a|line|time|budget|touch|bed|mind)\b", got[1]) else \
            f"I can't tell which app that is{'' if got[1] == HERE else f': {name} is not open'}. Open it, then say \u201cstay in this app\u201d."
    keep(device, name, programs)
    return f"I stay in {name} now: I won't read, touch or open anything else until you say \u201cuse all apps\u201d{' or close Glide' if device == 'laptop' else ', or for half an hour after your last task'}."
