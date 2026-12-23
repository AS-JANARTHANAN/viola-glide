"""What Windows itself can hear: Viola's own commands and the names of the programs on this PC, without a key or the internet.

ViolaDesktop.exe --ears does the listening (see engine/desktop/Ears.cs). It knows two ways: a list of commands, which it gets
right and quickly, and free speech in English, which it often gets wrong; that is used only when no key can listen.
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import installed_apps
import screen_plan

SURE, HALF = 0.8, 0.6  # how sure a single word must be, and an app's name while the sentence goes on
CLEAR = 0.38  # how sure a command of several words must be: ordinary talk stayed under 0.27, commands with an accent above 0.4
SHORT = 0.7  # an everyday phrase like "undo that": said as a command it got 0.87 and more, in talk up to 0.65
FREE = 0.5  # how sure free speech must be before it is carried out
VERBS = ["open", "start", "launch", "close", "switch to", "go to", "minimize", "maximize"]
AFTER = ["open", "open pannu", "open panni", "close pannu"]
PHRASES = ["scroll down", "scroll up", "scroll down a little", "scroll up a little", "page down", "page up", "go back", "go forward", "undo", "undo that",
           "redo", "redo that", "stop", "new tab", "open a new tab", "next tab", "refresh the page", "show the desktop", "minimize everything", "press enter", "press escape",
           "pause", "play", "scroll down pannu", "scroll up pannu", "undo pannu"]
OFTEN = ["blender", "davinci resolve", "premiere pro", "after effects", "photoshop", "whatsapp"]  # may run without being in the Start menu
_LIKE = re.compile(r"\s*(?:\(.*?\)|[\d.]+|™|®)\s*")


def need(text: str) -> float:
    """How sure Windows must be of this command: short everyday words are soon heard in talk ("did you see that": "redo that")."""
    return SURE if " " not in text else SHORT if text.lower() in PHRASES else CLEAR


def program() -> Path | None:
    p = Path(os.getenv("VIOLA_ENGINE") or "none").with_name("ViolaDesktop.exe")
    return p if p.is_file() and os.getenv("VIOLA_PC_EARS") != "0" else None


def names() -> dict[str, str]:
    """What may be said -> the program's own name (without its version: nobody says "Blender 5.2")."""
    out = {}
    for name, _id in installed_apps.refresh()[:300]:
        said = " ".join(_LIKE.sub(" ", name).split())
        if 2 < len(said) <= 40 and re.search(r"[A-Za-z]{2}", said):
            out.setdefault(said, name)
    known = {k.lower() for k in out}
    for short in (*installed_apps.SHORT, *screen_plan._APPS, *screen_plan._SITES, *OFTEN):
        if short not in known:
            out[short] = short
    return out


class Ears:
    """The listener while Glide is on. command: the whole command that was just said; start: "open X and", said so far."""

    dead = False

    def __init__(self, free: bool = False, exe: Path | None = None) -> None:
        self.names, self.on, self.todo = names(), threading.Event(), queue.Queue(400)
        self.reset()
        self.proc = subprocess.Popen([str(exe or program()), "--ears"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ask = {"free": free, "names": list(self.names), "verbs": VERBS, "after": AFTER, "phrases": PHRASES}
        self.proc.stdin.write((json.dumps(ask) + "\n").encode())
        self.proc.stdin.flush()
        for job in (self._read, self._write):
            threading.Thread(target=job, name="viola-ears", daemon=True).start()

    def reset(self) -> None:
        """A new phrase begins."""
        self.command, self.start, self.free, self.unsure, self.late, self.sure = "", "", "", "", 0.0, 0.0

    def took(self) -> None:
        """The command was carried out. Free speech answers later: what it still says about this phrase is not the next one."""
        self.reset()
        self.late = time.time() + 3.0

    def send(self, piece: bytes, stopped: bool = False) -> None:
        """The next piece of sound; stopped: he has just stopped speaking, so the answer is wanted now."""
        try:
            self.todo.put_nowait((1 if stopped else 0, piece))
        except queue.Full:
            pass

    def close(self) -> None:
        self.dead = True
        try:
            self.todo.put_nowait(None)
        except queue.Full:
            self.proc.kill()

    def _write(self) -> None:
        try:
            while job := self.todo.get():
                kind, piece = job
                self.proc.stdin.write(bytes([kind, len(piece) & 255, len(piece) >> 8]) + piece)
                self.proc.stdin.flush()
            self.proc.stdin.close()
            self.proc.wait(4)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            self.proc.kill()
        self.dead = True

    def _read(self) -> None:
        for raw in self.proc.stdout:
            try:
                self._heard(json.loads(raw))
            except ValueError:
                continue
        self.dead = True
        self.on.set()

    def _heard(self, m: dict) -> None:
        kind, text, sure = m.get("kind"), str(m.get("text") or ""), float(m.get("sure") or 0)
        if kind in ("on", "none"):
            self.on.set()
        elif kind == "trouble":
            print(f"[hear] {text[:120]}", flush=True)
        elif kind == "free" and m.get("final"):
            if time.time() < self.late:
                self.late = 0.0
            elif sure >= FREE:
                self.free = f"{self.free} {text}".strip()
            else:
                self.unsure = f"{self.unsure} {text}".strip()
        elif kind == "command" and (goes_on := re.match(r"(.+?) (?:and then|and|then)(?: \.\.\.)?$", text)):
            if sure >= HALF:
                self.start = self._named(goes_on[1]) + " and"
        elif kind in ("command", "command?") and m.get("final") and not text.endswith("...") and sure >= need(text):
            self.command, self.sure = self._named(text), sure

    def _named(self, text: str) -> str:
        """The command with the program's full name in it ("open Blender" -> "open Blender 5.2")."""
        for said in sorted(self.names, key=len, reverse=True):
            if m := re.search(rf"(?<!\w){re.escape(said)}(?!\w)", text, re.I):
                return text[:m.start()] + self.names[said] + text[m.end():]
        return text

    def words(self) -> str:
        """The sentence from what both ways of listening got: the command's own names, then the free rest."""
        if self.start and self.free:
            rest = re.split(r"\b(?:and|then)\b", self.free, maxsplit=1, flags=re.I)
            return f"{self.start} {rest[1].strip()}" if len(rest) == 2 and rest[1].strip() else self.start[:-4]
        return self.free or self.start[:-4]


class Speaker:
    """Does this PC play sound right now? Then a voice in the microphone may be the film's and not the user's."""

    def __init__(self) -> None:
        self.meter, self.level, self.over = None, 0.0, threading.Event()
        threading.Thread(target=self._watch, name="viola-speaker", daemon=True).start()

    @property
    def playing(self) -> bool:
        return self.level > 0.02

    def _watch(self) -> None:
        try:
            import comtypes
            from comtypes import GUID, HRESULT, COMMETHOD, IUnknown

            class Meter(IUnknown):
                _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
                _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue", (["out"], ctypes.POINTER(ctypes.c_float), "peak"))]

            class Device(IUnknown):
                _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
                _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], ctypes.POINTER(GUID), "iid"), (["in"], ctypes.c_uint32, "how"),
                                       (["in"], ctypes.c_void_p, "extra"), (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "it"))]

            class Devices(IUnknown):
                _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
                _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], ctypes.c_uint32, "flow"), (["in"], ctypes.c_uint32, "state"), (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown)), "all")),
                             COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_uint32, "flow"), (["in"], ctypes.c_uint32, "role"), (["out"], ctypes.POINTER(ctypes.POINTER(Device)), "one"))]

            try:
                comtypes.CoInitialize()
            except OSError:
                pass  # this thread has it already
            find = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=Devices, clsctx=comtypes.CLSCTX_ALL)
            n = 0
            while not self.over.wait(0.1):
                if n % 50 == 0:  # headphones may have been plugged in
                    self.meter = find.GetDefaultAudioEndpoint(0, 1).Activate(ctypes.byref(Meter._iid_), comtypes.CLSCTX_ALL, None).QueryInterface(Meter)
                n += 1
                self.level = max(self.meter.GetPeakValue(), self.level * 0.85)  # a pause between two words is still playing
        except Exception as e:  # noqa: BLE001
            print(f"[hear] speaker: {type(e).__name__}", flush=True)
            self.level = 0.0

    def close(self) -> None:
        self.over.set()
