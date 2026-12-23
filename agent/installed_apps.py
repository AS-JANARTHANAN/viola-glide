"""Every app in this PC's Start menu, by name, so "open X" works for any program and not only a fixed list.

Windows keeps the list (Get-StartApps): classic programs and Store apps alike, each with an id the shell can start. It is
read once in the background (about a second) and again when it is an hour old. Nothing is started from a path.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time

_apps: list[tuple[str, str]] = []  # (name, id)
_at = 0.0
_lock = threading.Lock()
# In the Start menu, but not apps to open for someone: removers, web pages, manuals, and what has its own rules.
SKIP = re.compile(r"\b(uninstall|remove|repair|readme|read me|release notes|license|website|documentation|manual)\b", re.I)
SHORT = {"vs code": "visual studio code", "vscode": "visual studio code", "ppt": "powerpoint", "file explorer": "file explorer",
         "files": "file explorer", "explorer": "file explorer", "calc": "calculator", "edge": "microsoft edge", "chrome": "google chrome",
         "resolve": "davinci resolve", "davinci": "davinci resolve", "da vinci": "davinci resolve", "da vinci resolve": "davinci resolve", "photo booth": "camera", "store": "microsoft store", "whats app": "whatsapp", "premiere": "adobe premiere pro",
         "photo shop": "adobe photoshop", "after effects": "adobe after effects"}


def refresh(force: bool = False) -> list[tuple[str, str]]:
    global _apps, _at
    if os.name != "nt" or (_apps and not force and time.time() - _at < 3600):
        return _apps
    with _lock:
        if _apps and not force and time.time() - _at < 3600:
            return _apps
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                  "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                                 capture_output=True, timeout=30, creationflags=0x08000000).stdout.decode("utf-8", "replace")
            rows = json.loads(out or "[]")
            _apps = [(r["Name"].strip(), r["AppID"]) for r in (rows if isinstance(rows, list) else [rows])
                     if r.get("Name") and r.get("AppID") and not SKIP.search(r["Name"]) and not r["AppID"].lower().startswith("http")]
            _at = time.time()
        except Exception:  # noqa: BLE001
            pass
    return _apps


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+#]+", text.lower())


def find(said: str) -> tuple[str, str] | None:
    """The app someone means: the exact name first, then every word they said, the shortest such name winning."""
    want = " ".join(_words(said))
    want = " ".join(_words(SHORT.get(want, want)))
    if not want:
        return None
    apps = refresh()
    for name, app_id in apps:
        if " ".join(_words(name)) == want:
            return name, app_id
    parts = want.split()
    hits = [(name, app_id) for name, app_id in apps if all(any(w.startswith(p) for w in _words(name)) for p in parts)]
    if not hits and len(parts) == 1 and len(want) > 4:  # "davinciresolve"
        hits = [(name, app_id) for name, app_id in apps if want in "".join(_words(name))]
    return min(hits, key=lambda x: len(x[0]), default=None)


def near(said: str, n: int = 6) -> list[str]:
    """Names to offer when nothing fits."""
    import difflib

    names = [name for name, _i in refresh()]
    return difflib.get_close_matches(said, names, n, 0.45)


def start(app_id: str) -> None:
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=0x08000000)
