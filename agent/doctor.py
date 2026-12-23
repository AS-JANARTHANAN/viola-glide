"""Viola checks herself: "check yourself" answers with what is missing for Glide to work, and what to do about each thing.

facts() only looks at this PC: no request is sent, no sound is recorded, and nothing private is in the answer.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import parts

ROOM = 300 << 20  # bytes: the program, its log and the pictures of a task need some space
_ASKED = re.compile(r"(?:please |viola |glide )*(?:(?:check|test) (?:yourself|viola|glide)|(?:run )?(?:a )?self[- ]?(?:check|test)|"
                    r"what(?:'s| is) wrong with (?:you|viola|glide)|(?:is|are) (?:you|viola|glide|everything) (?:working|ok|okay|ready)|why (?:don'?t|can'?t) you hear me)", re.I)


def asked(text: str) -> bool:
    return bool(_ASKED.fullmatch(" ".join(str(text or "").split()).strip(" .!?")))


def microphone() -> bool | None:
    """May ordinary programs use the microphone (Windows Settings, Privacy)? None when Windows doesn't say."""
    if sys.platform != "win32":
        return None
    import winreg

    where = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    for key in (where, where + r"\NonPackaged"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                if winreg.QueryValueEx(k, "Value")[0] == "Deny":
                    return False
        except OSError:
            return None
    return True


def writable(folder: Path) -> bool:
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def facts(data: Path, engine: str = "") -> dict:
    """What can be seen on this PC without asking anybody."""
    try:
        free = shutil.disk_usage(data).free
    except OSError:
        free = 0
    return {"writable": writable(data), "free": free, "engine": bool(engine) and os.path.isfile(engine), "mic": microphone(), "gone": parts.wrong()}


def problems(f: dict) -> list[str]:
    """What is wrong and how to fix it, the worst first. f: facts() and what the program knows about keys, voice and phone."""
    out = []
    if not f.get("keys"):
        out.append("There is no working AI key. Add a free one in Settings, Your AI.")
    elif f.get("wait", 0) > 0:
        out.append(f"Every AI you connected is at its limit just now. The first one is free again in about {_soon(f['wait'])}.")
    if not f.get("consent", True):
        out.append("Viola may not use this screen yet. Allow it in Settings, Your screen.")
    if not f.get("engine", True):
        out.append("A part of Viola is missing (viola.exe). A virus scanner may have removed it. Run ViolaSetup.exe again.")
    elif gone := f.get("gone"):
        more = f" and {len(gone) - 1} more" if len(gone) > 1 else ""
        out.append(f"A part of Viola is missing or broken ({gone[0]}{more}). A virus scanner may have removed it. Run ViolaSetup.exe again.")
    if not f.get("writable", True):
        out.append("Viola can't write in its folder. Chats and settings are not kept until that works.")
    elif f.get("free", ROOM) < ROOM:
        out.append(f"The drive is almost full: {f['free'] >> 20} MB are left. Free some space.")
    if not f.get("listen", True):
        out.append("Listening is switched off. Press the microphone in the Glide bar.")
    elif f.get("mic") is False:
        out.append("Windows keeps the microphone from programs. Switch it on in Windows Settings, Privacy & security, Microphone, \u201cLet desktop apps access your microphone\u201d.")
    elif not f.get("hears", True):
        out.append("Nothing can write down your voice. Add a free Gemini or Groq key, or download the speech model in Settings, Your voice.")
    phone = f.get("phone") or {}
    if phone.get("paired") and not phone.get("on"):
        out.append(f"{phone.get('name') or 'Your phone'} isn't connected. Open Viola on it; both have to be on the same Wi-Fi.")
    elif phone.get("on") and not phone.get("control"):
        out.append(f"Screen control is off on {phone.get('name') or 'your phone'}. Open Viola there and switch it on.")
    return out


def _soon(seconds: float) -> str:
    return f"{max(5, round(seconds))} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes" if seconds < 5400 else f"{round(seconds / 3600)} hours"


def answer(f: dict) -> str:
    bad = problems(f)
    if not bad:
        phone = " Your phone is connected." if (f.get("phone") or {}).get("on") else ""
        return "Everything Glide needs is there: AI, screen, voice and space." + phone
    return ("One thing needs you: " if len(bad) == 1 else f"{len(bad)} things need you: ") + " ".join(bad if len(bad) == 1 else (f"{i}. {b}" for i, b in enumerate(bad, 1)))
