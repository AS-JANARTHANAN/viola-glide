"""Another AI app thinks, Glide sees and moves: the Claude app does a task through viola_mcp.py.

A task started here is an ordinary Glide task: the same eyes, hands, questions to the user, undo and History. Only where Glide
would ask a model for the next steps, it hands the question to the app and waits for its answer.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import paths
import viola_mcp

IDLE = 240.0  # seconds without an answer from the app, then the task ends
WAIT = 220.0  # how long the app waits for the next screen in one call

_job = None  # the task the app is doing
_starting = ""  # the task that is being started: it may ask its first question before `_job` is set
_asked: queue.Queue = queue.Queue()
_given: queue.Queue = queue.Queue()
_turn: dict = {}  # the question that is waiting for the app's answer
_told = False  # the rules were already sent in this task


class Gone(RuntimeError):
    """The app doesn't answer any more."""


def mine(goal: str) -> bool:
    """Is this the task that is done from outside?"""
    end = time.time() + 10
    while _starting == goal and time.time() < end:
        time.sleep(0.01)
    return _job is not None and not _job.result and _job.goal == goal


def ask(rules: str, user: str, shots: list[str]) -> str:
    """Called by the running task: the app's next steps, as the JSON a model would write."""
    _asked.put({"rules": rules, "text": user, "shots": [s for s in shots if s]})
    end, job = time.time() + IDLE, _job
    while time.time() < end and job is _job and not job.over:
        try:
            return _given.get(timeout=0.3)
        except queue.Empty:
            continue
    raise Gone("Claude stopped answering, so I stopped here.")


def _next() -> dict:
    """Wait for the next question of the task, or its end."""
    global _turn, _told
    end = time.time() + WAIT
    while time.time() < end:
        try:
            _turn = _asked.get(timeout=0.2)
        except queue.Empty:
            if _job is None or _job.result:
                return {"text": f"Finished: {_job.result if _job else 'stopped'}", "finished": True}
            continue
        rules = "" if _told else ("Decide the next steps and send them with glide_steps. This is how they are written (\"Reply with JSON\" means: "
                                  "put these actions in glide_steps):\n" + _turn["rules"] + "\n\n")
        _told = True
        return {"text": rules + _turn["text"], "shots": _turn["shots"]}
    return {"text": "Nothing new yet: Glide may be waiting for the user's answer on the screen. Call glide_steps with an empty list to go on waiting."}


def start(goal: str, begin) -> dict:
    """begin(goal) -> (job, why not). Starts the task and returns its first screen."""
    global _job, _told, _turn, _starting
    if not goal.strip():
        return {"error": "Say what the task is."}
    if _job is not None and not _job.result:
        return {"error": "Glide is still busy with the task before. Finish it, or call glide_stop."}
    for q in (_asked, _given):
        while not q.empty():
            q.get_nowait()
    _told, _turn = False, {}
    _starting = goal.strip()
    try:
        _job, why = begin(_starting)
    finally:
        _starting = ""
    if why:
        _job = None
        return {"error": why}
    return _next()


def steps(req: dict) -> dict:
    """The app's next steps go to the task; returns what the screen shows after them."""
    global _turn
    if _job is None:
        return {"error": "No Glide task is running. Start one with glide."}
    if req.get("actions") and _turn:
        _turn = {}
        _given.put(json.dumps({k: req[k] for k in ("plan", "at", "fact", "actions") if k in req}, ensure_ascii=False))
    elif _turn:  # it only looked: the same question again
        return {"text": _turn["text"], "shots": _turn["shots"]}
    return _next()


# --- Putting it into the Claude app ----------------------------------------------------------------------------------

def _downloads() -> Path:
    """Where the user finds the file again from Claude's own file window."""
    there = Path.home() / "Downloads"
    return there if there.is_dir() else paths.DATA


def bundle() -> Path:
    """The extension for the Claude app, made for this PC: it starts viola_mcp.py with Viola's own Python."""
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").exists():
        python = python.with_name("python.exe")
    about = {"manifest_version": "0.3", "name": "viola-glide", "display_name": "Viola Glide", "version": viola_mcp.VERSION,
             "description": "Claude does tasks on this PC's screen through Viola's Glide.",
             "long_description": "You talk to Claude; Glide shows it the screen and carries out its steps. Viola has to be open. It asks you itself before "
                                 "it sends, deletes or buys anything, and stays out of password and banking windows.",
             "author": {"name": "Viola"}, "tools": [{"name": t["name"], "description": t["description"][:120]} for t in viola_mcp.TOOLS],
             "compatibility": {"platforms": ["win32"]},
             "server": {"type": "python", "entry_point": "viola_mcp.py",
                        "mcp_config": {"command": str(python), "args": ["${__dirname}/viola_mcp.py", str(paths.DATA)]}}}
    out = _downloads() / "Viola for Claude.mcpb"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(about, indent=2))
        z.write(viola_mcp.__file__, "viola_mcp.py")
    return out


def _known(name: str) -> bool:
    """Does Windows know this ending (".mcpb") or kind of link ("claude")?"""
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, name))
        return True
    except OSError:
        return False


def _show(file: Path) -> None:
    """The file, selected in its folder."""
    subprocess.Popen(f'explorer.exe /select,"{file}"')


STEPS = ("1.  In the Claude app, open Settings, then Desktop app at the bottom left.\n"
         "2.  Next to Extensions, press Manage, then Advanced settings.\n"
         "3.  Press Install Extension and choose “Viola for Claude” in your Downloads folder. Then press Install.\n"
         "4.  Give Claude a task in the Claude app. Keep Viola open.\n"
         "An older Claude app has Extensions directly in its Settings.")


def connect(open_file=getattr(os, "startfile", None), show=_show) -> dict:
    """Give the extension to the Claude app. Some versions open the file themselves, others take it in their settings."""
    if not _known("claude"):
        return {"state": "none", "text": "The Claude app isn't on this PC. Get it at claude.ai/download, sign in there, then press this again."}
    file = bundle()
    if _known(".mcpb"):
        open_file(str(file))
        return {"state": "ok", "text": "Claude asks you to install Viola Glide: press Install. Then give Claude a task. Keep Viola open."}
    show(file)
    return {"state": "ok", "text": STEPS}
