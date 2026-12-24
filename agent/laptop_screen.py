"""Viola uses the laptop screen like a person: the laptop half of screen_agent (the server decides each step).

Runs inside laptop_daemon.py. Same protocol as the phone (ViolaScreenService.kt):
status/<space>/laptop_screen/cmd  <- one action at a time from the server: read, tap, type, key, scroll, back,
                                     open_url, open_path, wait, end (each with a session id)
status/<space>/laptop_screen/state -> what the foreground window shows now, as numbered lines

Privacy and safety are enforced HERE, not in a prompt:
- Password fields never leave the laptop ("[password field]") and can't be typed into.
- Sensitive windows (password managers, sign-in/credential prompts, InPrivate/Incognito, banking/UPI pages) are
  hidden completely: no text, no screenshot.
- Off-limits apps (this Claude app, terminals, code editors, Task Manager, Registry...) are SEE-ONLY: they show in
  the screenshot, so Viola knows what is on screen, but the agent never clicks, types or presses keys in them.
  Any of them (one app, or "all") can be UNLOCKED for one takeover, so the agent can read, type and modify there: only by
  an "unlock_app" command with approved=True, which the server sends only after user approval AND the security code.
  Sensitive windows (passwords, banking, UPI, private browsing) are never unlocked, and payments are always refused.
- Every step carries a screenshot of the target monitor, with the element numbers drawn on it, so the model
  sees the screen as the user does. Sensitive windows are blacked out of it.
- Anything that sends, posts, deletes, installs, buys, submits or changes settings is refused unless the server
  sends approved=True, which it does only after user approval AND the security code. Payments are always refused.
- Programs and scripts are never started (open_path opens folders and documents only).
- A small always-on-top bar shows "Viola is using the laptop" with Stop while a session runs.
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import queue
import re
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

from store import firestore

import acting
import app_keys
import blender_work
import drawn_text
import guard
import links
import number_box
import installed_apps
import paths
import screen_eye as eye
import screen_link
import screen_text
import stay
import sync_paths
from wa_tools import _me

MAX_NODES = 150
MAX_ICONS = 90
ICONS = ("button", "check", "radio", "dropdown", "tab", "link", "menu", "slider")
WALK_SECONDS = 2.5
# A takeover stays live until stopped. Only a real failure ends it automatically: no word from the server at all
# (neither the direct link nor Firestore) for this long.
LOST_SECONDS = 900
UNLOCK_SECONDS = 1800  # an unlocked app locks again after this long without use, even if the takeover goes on

OFF_LIMITS = {  # never read or operated (lower-case exe names)
    "claude.exe", "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "openconsole.exe",
    "code.exe", "antigravity.exe", "cursor.exe", "windsurf.exe", "taskmgr.exe", "regedit.exe", "mmc.exe",
    "mstsc.exe", "systemsettings.exe", "control.exe", "devenv.exe", "idea64.exe", "studio64.exe",
}
# Apps eligible for a verified one-session unlock (friendly name -> exe names).
UNLOCKABLE = {
    "terminal": {"windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "openconsole.exe"},
    "claude": {"claude.exe"},
    "vscode": {"code.exe"}, "cursor": {"cursor.exe"}, "windsurf": {"windsurf.exe"}, "antigravity": {"antigravity.exe"},
    "visualstudio": {"devenv.exe"}, "intellij": {"idea64.exe"}, "androidstudio": {"studio64.exe"},
    "taskmanager": {"taskmgr.exe"}, "registry": {"regedit.exe"}, "settings": {"systemsettings.exe"},
    "controlpanel": {"control.exe"}, "mmc": {"mmc.exe"}, "remotedesktop": {"mstsc.exe"},
}
UNLOCK_ALIASES = {"powershell": "terminal", "cmd": "terminal", "windows terminal": "terminal", "command prompt": "terminal",
                  "claude code": "claude", "claude app": "claude", "code": "vscode", "vs code": "vscode",
                  "visual studio code": "vscode", "visual studio": "visualstudio", "android studio": "androidstudio",
                  "task manager": "taskmanager", "regedit": "registry", "registry editor": "registry",
                  "windows settings": "settings", "control panel": "controlpanel", "services": "mmc",
                  "remote desktop": "remotedesktop"}
UNLOCK_USED = [0.0]
UNLOCKED: set[str] = set()  # exe names unlocked in the current takeover (cleared when it starts and ends)


def unlock_names(app: str) -> set[str]:
    key = " ".join((app or "").lower().replace(".exe", "").split())
    key = UNLOCK_ALIASES.get(key, key).replace(" ", "")
    if key in ("all", "everything", "every app", "allapps"):
        return set(OFF_LIMITS)
    if key in UNLOCKABLE:
        return set(UNLOCKABLE[key])
    for exes in UNLOCKABLE.values():  # an exe name
        if f"{key}.exe" in exes:
            return set(exes)
    return set()


SENSITIVE_APPS = {
    "credentialuibroker.exe", "consent.exe", "logonui.exe", "lockapp.exe", "keepass.exe", "keepassxc.exe",
    "1password.exe", "bitwarden.exe", "lastpass.exe", "dashlane.exe", "authy.exe",
}
SENSITIVE_TITLE = re.compile(
    r"inprivate|incognito|password|passkey|sign[ -]?in(?!g)|\bsigning (?:you )?in\b|\blog[ -]?in|login|\botp\b|net ?banking|internet banking|\bbank\b|"
    r"\bupi\b|paytm|phonepe|google pay|\bgpay\b|bhim|razorpay|wallet|aadhaar|\bpan card\b|credential|keychain", re.I)
PAYMENT = re.compile(r"\bupi\b|credit card|debit card|\bcard\b|net ?banking|wallet|\bemi\b|pay now|pay ₹|make payment", re.I)
COD = re.compile(r"cash on delivery|pay on delivery", re.I)
RISKY = re.compile(
    r"\b(send|post|publish|tweet|reply all|delete|remove|uninstall|install|buy|purchase|place (your )?order|"
    r"checkout|check out|pay|submit|transfer|format|reset|sign out|log ?out|discard|empty|erase|confirm|apply|"
    r"save changes|unsubscribe|accept|agree|allow)\b", re.I)
# A box that warns of something nobody can take back: there every button but the way out is the user's to press
FINAL = re.compile(r"(?:can ?not|can[\u2019']?t|can never) be (?:undone|reversed|recovered|restored)|permanently|no undo\b|lost forever", re.I)
WAY_OUT = re.compile(r"\s*(?:cancel|no|close|back|go back|keep(?: .*)?|don[\u2019']?t .*|not now|help|learn more|details)\s*", re.I)
# Steps the rules refuse for good: a card on the bar ("'Pressing Pay' was stopped: ..."). Not "look again" ones, and
# not "needs the user's yes" (that is a question in Viola's bubble).
RULE_REFUSALS = (
    (re.compile(r"payment option \(never\)", re.I), "payments are never done by Viola."),
    (re.compile(r"window is private|private or off-limits", re.I), "that window is private (passwords, banking or private browsing)."),
    (re.compile(r"is see-only for Viola", re.I), ""),
    (re.compile(r"never types this command", re.I), ""),
    (re.compile(r"told me to stay in", re.I), ""),
    (re.compile(r"dragging in File Explorer moves files", re.I), "dragging in File Explorer moves files; you do that yourself."),
    (re.compile(r"Viola's own bar", re.I), "Viola never answers Viola's own questions; you do."),
)


def rule_refusal(err: str | None) -> str | None:
    """Why a step was refused for good, in the user's words; None when it wasn't (or it was only "look again")."""
    if not err or not err.startswith("Refused"):
        return None
    for pattern, why in RULE_REFUSALS:
        if pattern.search(err):
            return why or err.removeprefix("Refused:").strip()
    return None



# --- Commands that are never typed for the user (guard.py), wherever a line can run something -------------------------------

SHELLS = UNLOCKABLE["terminal"]
IDES = {exe for name in ("vscode", "cursor", "windsurf", "antigravity", "visualstudio", "intellij", "androidstudio") for exe in UNLOCKABLE[name]}
_lines: dict[int, str] = {}  # what Glide has typed on the open line of each terminal


def shell_refusal(hwnd: int, exe: str, text: str) -> str | None:
    """Why this text must not be typed there, or None. A command typed in pieces is read as one. Editors have a terminal of
    their own, so a single line counts there too; a whole file being written doesn't."""
    if exe in SHELLS:
        text = (_lines.get(hwnd, "") + text)[-guard.MOST:]
    elif exe != "explorer.exe" and (exe not in IDES or "\n" in text.strip()):
        return None
    if why := guard.dangerous(text):
        return f"Refused: Viola never types this command, because it {why}. Type it yourself if you want that."
    if exe in SHELLS:
        _lines[hwnd] = text.replace("\r", "\n").rsplit("\n", 1)[-1]
    return None


def shell_done(hwnd: int) -> None:
    """The open line was sent or cleared."""
    _lines.pop(hwnd, None)


TAMIL = re.compile(r"[\u0B80-\u0BFF]")


def where_words(rects: list[tuple], tamil: bool = False) -> list[str]:
    """Names for things that share one name, by where they are: top / bottom, left / right, else first, second."""
    mids = [((r[0] + r[2]) / 2, (r[1] + r[3]) / 2) for r in rects]
    xs, ys = [m[0] for m in mids], [m[1] for m in mids]
    if len(rects) == 2 and abs(ys[0] - ys[1]) >= abs(xs[0] - xs[1]):
        top = ys[0] <= ys[1]
        words = ("மேலே உள்ளது", "கீழே உள்ளது") if tamil else ("The top one", "The bottom one")
        return [words[0], words[1]] if top else [words[1], words[0]]
    if len(rects) == 2:
        left = xs[0] <= xs[1]
        words = ("இடது பக்கம்", "வலது பக்கம்") if tamil else ("The left one", "The right one")
        return [words[0], words[1]] if left else [words[1], words[0]]
    order = sorted(range(len(rects)), key=lambda i: (round(ys[i] / 24), xs[i]))
    names = (["முதலாவது", "இரண்டாவது", "மூன்றாவது", "நான்காவது"] if tamil
             else ["The first one", "The second one", "The third one", "The fourth one"])
    out = [""] * len(rects)
    for rank, i in enumerate(order):
        out[i] = names[min(rank, 3)]
    return out



MESSAGE_BOX = re.compile(r"\bmessages?\b|\breply\b|\bcomment\b|^type to |compose|what.s on your mind|start a post", re.I)
SECRET_FIELD = re.compile(r"password|passcode|\botp\b|\bpin\b|cvv|card number|security code|one[- ]time", re.I)
NOT_OPENED = {".exe", ".bat", ".cmd", ".ps1", ".msi", ".vbs", ".js", ".jse", ".wsf", ".scr", ".com", ".lnk", ".reg",
              ".hta", ".cpl", ".jar", ".py", ".pyw", ".sh"}
# Shortcuts: any ordinary one, because every app has its own (space = play, ctrl+b = cut a clip, shift+z = fit).
NAMED_KEYS = {
    "enter": "{Enter}", "return": "{Enter}", "tab": "{Tab}", "escape": "{Esc}", "esc": "{Esc}", "backspace": "{Back}",
    "delete": "{Delete}", "del": "{Delete}", "space": "{Space}", "insert": "{Insert}", "up": "{Up}", "down": "{Down}",
    "left": "{Left}", "right": "{Right}", "pageup": "{PageUp}", "pagedown": "{PageDown}", "home": "{Home}", "end": "{End}",
    "plus": "{Add}", "minus": "{Subtract}", **{f"f{i}": f"{{F{i}}}" for i in range(1, 13)},
}
# Never: closing Windows or apps by key, running programs, deleting for good, a private browser window, devtools.
NO_KEYS = {"alt+f4", "ctrl+alt+delete", "ctrl+shift+escape", "ctrl+shift+esc", "ctrl+shift+delete", "shift+delete",
           "ctrl+shift+n", "ctrl+shift+p", "ctrl+shift+i", "ctrl+shift+j", "f12"}
MOVES = {"{up}", "{down}", "{left}", "{right}", "{pageup}", "{pagedown}", "{home}", "{end}", "{tab}", "{shift}{tab}", "{esc}",
         "{enter}", "{space}", "{f5}", "{ctrl}{tab}", "{alt}{left}", "{alt}{right}", "{ctrl}l", "{ctrl}t", "{ctrl}f", "{ctrl}w",
         "{ctrl}a", "{ctrl}s", "{ctrl}{home}", "{ctrl}{end}"}
REAL_ENTER = {"winword.exe", "wordpad.exe", "notepad.exe", "onenote.exe", "powerpnt.exe", "code.exe", "cursor.exe", "idea64.exe",
              "studio64.exe", "antigravity.exe", "windsurf.exe", "devenv.exe"}  # documents: Enter is only a new line there
DELETES_THINGS = {"explorer.exe", "outlook.exe", "olk.exe", "thunderbird.exe", "hxoutlook.exe"}
FRESH_BOX = re.compile(r"address and search|search|\burl\b|find|filter|file name|look up", re.I)  # typed into anew each time


def key_sequence(keys: str) -> str:
    """"ctrl+shift+z" as SendKeys wants it, or "Refused: ..."."""
    k = (keys or "").lower().replace(" ", "")
    if k in NO_KEYS or not k:
        return f"Refused: {keys!r} is never pressed by Viola."
    plus = k.endswith("++") or k == "+"
    parts = [x for x in k.rstrip("+").split("+") if x] + (["plus"] if plus else [])
    *mods, last = parts or [""]
    if any(m not in ("ctrl", "shift", "alt") for m in mods):
        return "Refused: only ctrl, shift and alt go with a key (never the Windows key)."
    seq = NAMED_KEYS.get(last) or (last if len(last) == 1 and last.isascii() and last.isprintable() and last not in "{}" else "")
    if not seq:
        return f"Refused: {last!r} isn't a key. Use one key with ctrl, shift or alt, like ctrl+shift+z, space or f5."
    return "".join("{" + m.capitalize() + "}" for m in mods) + seq


ROLES = {
    "ButtonControl": "button", "EditControl": "field", "HyperlinkControl": "link", "MenuItemControl": "menu",
    "ListItemControl": "item", "TabItemControl": "tab", "CheckBoxControl": "check", "RadioButtonControl": "radio",
    "ComboBoxControl": "dropdown", "TreeItemControl": "tree", "DataItemControl": "row", "TextControl": "text",
    "SplitButtonControl": "button", "DocumentControl": "doc", "HeaderItemControl": "header",
}


def _log(msg: str) -> None:
    try:
        with paths.data("daemon.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} laptop_screen: {guard.clean(msg)}\n")
    except Exception:
        pass


# --- Which window, and is it allowed ----------------------------------------------------------------------

_k32 = ctypes.windll.kernel32
_u32 = ctypes.windll.user32
try:  # real pixels, not 125%-scaled ones: otherwise the bar, glow and clicks cover only part of the screen
    _u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
except Exception:  # noqa: BLE001
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        pass


def exe_of(pid: int) -> str:
    h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
        return Path(buf.value).name.lower() if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        _k32.CloseHandle(h)


def foreground() -> tuple[int, str, str]:
    """(hwnd, exe, title) of the window in front."""
    hwnd = _u32.GetForegroundWindow()
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    n = _u32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _u32.GetWindowTextW(hwnd, buf, n + 1)
    return hwnd, exe_of(pid.value), buf.value


def verdict(exe: str, title: str) -> str:
    """'' when Viola may read and operate this window, else why not."""
    if UNLOCKED and time.time() - UNLOCK_USED[0] > UNLOCK_SECONDS:
        UNLOCKED.clear()
    if exe in OFF_LIMITS and exe in UNLOCKED and not (SENSITIVE_TITLE.search(title or "")):
        return ""
    if exe in OFF_LIMITS:
        return f"BLOCKED: {exe} is off-limits; Viola never reads or operates it."
    if exe in SENSITIVE_APPS or SENSITIVE_TITLE.search(title or ""):
        return "SENSITIVE WINDOW HIDDEN (passwords, banking or private browsing): Viola can't see or touch it."
    if stay.where("laptop") and exe not in ("viola.exe", "violadesktop.exe") and stay.outside("laptop", exe, title):
        return f"SENSITIVE WINDOW HIDDEN: {stay.why('laptop')}."  # hidden like a private one: no text and no picture of it
    return ""


def kept_app(name: str) -> tuple[str, set[str]]:
    """(name, its .exe names) of the open program that is meant, for "stay in Blender". No names when it isn't open or may not be used."""
    if name == stay.HERE:
        session = CURRENT.get("session")
        reader = getattr(session, "reader", None)
        h = reader.target if reader and reader.target and _u32.IsWindow(reader.target) else LAST_SEEN.get("hwnd", 0)
        found = [h] if h and _u32.IsWindow(h) and class_of(h) not in SHELL_CLASSES else []
    else:
        found = [h for h in open_windows() if _named(h, name)]
        found.sort(key=lambda h: name.split()[0] not in window_info(h)[0])  # the program itself before a folder or file with that name
    found = [h for h in found if window_info(h)[0] and not is_viola_app(h) and window_info(h)[0] not in OFF_LIMITS - UNLOCKED | SENSITIVE_APPS]
    return (app_name(found[0]) if found else name.title()), {window_info(h)[0] for h in found[:1]}


# --- Reading the window (UI Automation) -------------------------------------------------------------------

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
FOCUS_THIEVES = {"python.exe", "pythonw.exe", "claude.exe", ""}  # exclude agent windows and chat with Claude


SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "Windows.UI.Core.CoreWindow",
                 "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland", "XamlExplorerHostIslandWindow"}


def class_of(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _u32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def newest_browser() -> int:
    """The front-most visible browser window (EnumWindows goes top to bottom)."""
    found: list[int] = []

    def cb(h, _):
        if _u32.IsWindowVisible(h) and window_info(h)[0] in BROWSERS and window_info(h)[1]:
            found.append(h)
            return False
        return True

    _u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
    return found[0] if found else 0


def window_info(hwnd: int) -> tuple[str, str]:
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    n = _u32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _u32.GetWindowTextW(hwnd, buf, n + 1)
    return exe_of(pid.value), buf.value


def force_front(h: int) -> bool:
    """Really bring a window to the front: Windows refuses SetForegroundWindow from a background program (the new
    Chrome window stayed behind Claude), unless input is attached to the window in front and an Alt tap lets it."""
    if not h or not _u32.IsWindow(h):
        return False
    if _u32.IsIconic(h):
        _u32.ShowWindow(h, 9)  # SW_RESTORE
    fg = _u32.GetForegroundWindow()
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    other = _u32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(other and other != me and _u32.AttachThreadInput(me, other, True))
    try:
        _u32.keybd_event(0x12, 0, 0, 0)  # Alt down/up: unlocks SetForegroundWindow for this process
        _u32.keybd_event(0x12, 0, 2, 0)
        _u32.ShowWindow(h, 5)  # SW_SHOW
        _u32.BringWindowToTop(h)
        _u32.SetForegroundWindow(h)
        _u32.SetActiveWindow(h)
    finally:
        if attached:
            _u32.AttachThreadInput(me, other, False)
    time.sleep(0.2)
    return _u32.GetForegroundWindow() == h


def windows_of(name: str) -> list[int]:
    """Visible top-level windows whose exe or title matches name ("chrome", "claude", "notepad"), top first."""
    name = name.lower().replace(".exe", "").strip()
    alias = {"clock": "claude", "cloud": "claude", "claud": "claude", "file explorer": "explorer",
             "files": "explorer", "edge": "msedge", "calculator": "calculatorapp", "paint": "mspaint"}
    name = alias.get(name, name)
    found: list[int] = []

    def cb(h, _):
        if _u32.IsWindowVisible(h) and class_of(h) not in SHELL_CLASSES:
            exe, title = window_info(h)
            if title and (name in exe.lower() or name in title.lower()):
                found.append(h)
        return True

    _u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
    return found


def _named(h: int, name: str) -> bool:
    """Is this window what the user calls it: by its program ("chrome") or its own title ("settings"), never by a page inside a browser?"""
    exe, title = window_info(h)
    name = {"edge": "msedge", "file explorer": "explorer", "files": "explorer", "vs code": "code", "word": "winword", "powerpoint": "powerpnt", "google chrome": "chrome"}.get(name, name)
    return name in exe.replace(".exe", "").replace(".root", "") or exe not in BROWSERS | {"claude.exe"} and name in title.lower()


def to_close(keep: str, windows: list[int]) -> tuple[list[int], list[int], str]:
    """For "close everything except ...": (windows to close, windows Viola must leave alone, a name nobody has). With an
    unknown name nothing may be closed: a misheard "crome" would otherwise close Chrome."""
    ours = {"viola", "glide", "viola app"}
    names: list[str] = []
    for part in re.split(r"\s*(?:,|;|&|\band\b)\s*", keep.lower()):
        part = re.sub(r"\b(?:the|my|apps?|windows?|programs?)\b", "", part).strip(" .")
        if part and part not in ours and not any(_named(h, part) for h in windows):
            names += part.split()  # "chrome claude", said without a comma
        elif part:
            names.append(part)
    if lost := next((n for n in names if n not in ours and not any(_named(h, n) for h in windows)), ""):
        return [], [], lost
    others = [h for h in windows if not any(_named(h, n) for n in names if n not in ours)]
    left = [h for h in others if window_info(h)[0] != "systemsettings.exe" and verdict(*window_info(h))]
    return [h for h in others if h not in left], left, ""


def open_windows() -> list[int]:
    """Every program window on the taskbar, minimized ones too, without Viola's own."""
    found: list[int] = []

    def cb(h, _):
        if _u32.IsWindowVisible(h) and class_of(h) not in SHELL_CLASSES and not _u32.GetWindow(h, 4) and _really_shown(h) and not is_viola_app(h):
            exe, title = window_info(h)
            if title and exe not in ("python.exe", "pythonw.exe", "viola.exe", "", "nvidia overlay.exe", "textinputhost.exe"):
                found.append(h)
        return True

    _u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
    return found


FRIENDLY = {"chrome.exe": "Google Chrome", "msedge.exe": "Microsoft Edge", "firefox.exe": "Firefox",
            "claude.exe": "Claude app", "explorer.exe": "File Explorer", "notepad.exe": "Notepad",
            "winword.exe": "Word", "excel.exe": "Excel", "powerpnt.exe": "PowerPoint", "code.exe": "VS Code",
            "spotify.exe": "Spotify", "vlc.exe": "VLC", "whatsapp.exe": "WhatsApp", "antigravity.exe": "Antigravity"}


def is_viola_app(h: int) -> bool:
    """Viola's own window (chat and calls; the older one is an Edge window titled "Viola"): never a place to work."""
    exe, title = window_info(h)
    return exe == "violadesktop.exe" or exe == "msedge.exe" and title.strip() == "Viola"


def pid_of(h: int) -> int:
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value


def app_name(h: int) -> str:
    exe, title = window_info(h)
    if is_viola_app(h):
        return "Viola app (your own call window)"
    if exe == "applicationframehost.exe":  # Store apps (Settings, Calculator, Photos...) all run in this host
        return title[:30] or "App"
    return FRIENDLY.get(exe, exe.replace(".exe", ""))


def _really_shown(h: int) -> bool:
    """Not a tool/overlay window (NVIDIA overlay) and not cloaked (suspended Store apps look visible but aren't)."""
    if _u32.GetWindowLongW(h, -20) & 0x80:  # WS_EX_TOOLWINDOW
        return False
    cloaked = ctypes.c_int(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(h), 14, ctypes.byref(cloaked), 4)
    except Exception:
        pass
    return not cloaked.value


def real_windows() -> list[int]:
    """Visible app windows top to bottom, without Viola's own (bar, glow, app) and the taskbar/desktop."""
    found: list[int] = []

    def cb(h, _):
        if _u32.IsWindowVisible(h) and not _u32.IsIconic(h) and class_of(h) not in SHELL_CLASSES:
            exe, title = window_info(h)
            if title and exe not in ("python.exe", "pythonw.exe", "", "nvidia overlay.exe") and not is_viola_app(h) \
                    and _really_shown(h):
                found.append(h)
        return True

    _u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
    return found


def windows_line(skip: int) -> str:
    """'Other open windows' for the model: which apps are open (Chrome is not Edge), sensitive titles hidden."""
    parts = []
    for h in real_windows()[:10]:
        if h == skip:
            continue
        exe, title = window_info(h)
        why = verdict(exe, title)
        name = app_name(h)
        parts.append(f"{name} (frame only)" if "BLOCKED" in why else f"{name} (private)" if why
                     else f"{name}: {title[:50]}")
    return "Other open windows (top first; switch with window/front, move away with minimize): " + (
        " | ".join(parts) if parts else "none")


# Apps Viola may start ("open Chrome"): ordinary apps only, never terminals, scripts or installers.
APPS = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
        "firefox": "firefox.exe", "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe",
        "paint": "mspaint.exe", "explorer": "explorer.exe", "file explorer": "explorer.exe", "files": "explorer.exe",
        "vlc": "vlc.exe", "spotify": "spotify.exe", "word": "winword.exe", "excel": "excel.exe",
        "powerpoint": "powerpnt.exe"}


FITS = {"type": ("field",), "set": ("number", "slider", "field", "dropdown"), "tap": ("button", "tab", "menu", "item", "link", "check", "radio", "dropdown"),
        "drag": ("item", "slider", "image")}  # which kind of thing each action is usually for
SAID_KINDS = {"tab": "tab", "button": "button", "menu": "menu", "field": "field", "box": "field", "slider": "slider", "link": "link",
              "checkbox": "check", "dropdown": "dropdown", "item": "item", "icon": "button", "option": "item"}
_KIND_WORDS = re.compile(r"\b(the|a|an|button|tab|menu|field|box|slider|link|icon|checkbox|option|item|panel|dropdown|please)\b")


def plain_name(text: str) -> str:
    """A name without case, punctuation, shortcut hints: "Design Tab" and "Design" are the same thing."""
    t = re.sub(r"\((?:ctrl|alt|shift|f\d+)[^)]*\)|\b(?:ctrl|alt|shift)\+\S+", " ", (text or "").lower())
    t = " ".join(re.sub(r"[^\w%+#.]+", " ", t).split())
    return " ".join(_KIND_WORDS.sub(" ", t).split()) or t


def name_score(want: str, label: str) -> float:
    """How well a label fits the user's words: the same 4, starts with it 3, has it 2, has every word 1.5, else 0."""
    have = plain_name(label)
    if not want or not have:
        return 0.0
    if have == want:
        return 4.0
    if re.match(re.escape(want) + r"\b", have):
        return 3.0
    if re.search(r"\b" + re.escape(want) + r"\b", have):
        return 2.0
    words = want.split()
    return 1.5 if len(words) > 1 and all(re.search(r"\b" + re.escape(w), have) for w in words) else 0.0


def _is_popup(h: int) -> bool:
    """A menu, drop-down or floating panel of any toolkit: a small window without a title bar that is really shown."""
    if class_of(h) in ("#32768", "Chrome_WidgetWin_2", "ComboLBox", "Microsoft.UI.Content.PopupWindowSiteBridge"):
        return True
    r = wintypes.RECT()
    _u32.GetWindowRect(h, ctypes.byref(r))
    w, ht = r.right - r.left, r.bottom - r.top
    if w < 24 or ht < 16 or w * ht > _u32.GetSystemMetrics(0) * _u32.GetSystemMetrics(1) * 0.7 or _u32.IsIconic(h):
        return False
    style, ex = _u32.GetWindowLongW(h, -16), _u32.GetWindowLongW(h, -20)
    if style & 0x00C00000 == 0x00C00000 or ex & 0x20 or not style & 0x80000000:  # a title bar, click-through, not a pop-up
        return False
    cloaked = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(h), 14, ctypes.byref(cloaked), 4)
    return not cloaked.value


def fits(name: str, most: int = 32) -> str:
    """A button's own name as it fits beside it; "" for an icon that has none."""
    name = " ".join(str(name or "").split()).lstrip("~")
    if re.match(r"\(icon at \d", name):
        return ""
    return name if len(name) <= most else name[:most].rsplit(" ", 1)[0] + "\u2026"


def icon_scraps(text: str, box: tuple, icons: list) -> bool:
    """Letters that were only read into the drawings of icons ("or-a" out of a crop sign and a T)?"""
    return not re.search(r"[^\W\d_][^\s\x00-\x40]{2}", text) and any(box[0] < r[2] and box[2] > r[0] and box[1] < r[3] and box[3] > r[1] for r in icons)


def short_name(text: str) -> str:
    """The name out of a model's description: "the Export button, top right of the toolbar" -> "Export"."""
    text = re.split(r"[,;:(]|\s[-\u2013\u2014]\s|\s(?:at|in|on|near|next to|top|bottom)\s", " ".join(str(text or "").split()).strip("\"'\u201c\u201d "))[0]
    return re.sub(r"^(?:the|a|an)\s+|\s+(?:button|icon)$", "", text.strip("\"'\u201c\u201d "), flags=re.I).strip("\"'\u201c\u201d")


class Reader:
    """All UI Automation calls happen on one thread (COM). Works on ONE target window: the one in front, unless
    focus jumps to Viola's own windows or the Claude app, then it stays on the window it was working in."""

    def __init__(self) -> None:
        import uiautomation as auto

        self.auto = auto
        self.nodes: dict[int, object] = {}
        self.labels: dict[int, str] = {}
        self.rects: dict[int, tuple] = {}
        self.mute: set = set()  # fields that say they are empty whatever is in them
        self.lit = ""  # the brightness of the face after the last "light", measured
        self.face_seen: tuple | None = None  # (place of the video, face in it) until another clip or frame is shown
        self.final: list[tuple] = []  # where the screen says that something can't be undone
        self.needs_yes: tuple | None = None  # what last needed a yes: label, rectangle, when
        self.ambiguous: tuple | None = None  # things that share the name that was used
        self.kinds: dict[int, str] = {}
        self.unnamed: set[int] = set()  # numbers whose label is a hint, or that have none: told apart by their place
        self.target = 0
        self.zoomed = None  # a part of the picture the model wants enlarged
        self.pressed = ""  # "quietly": the last button was pressed through Windows, without the mouse
        self.mode = "drive"  # observe, guide, background or drive (see MODES)
        self.ring = eye.Ring()
        self.core = None  # the native eyes (viola.exe core), when the engine is there; else Python does it
        self.plain = False  # a quick look for names only
        self.strip = None
        self.video = None  # where an editor's video picture was at the last full look
        self.point = lambda x, y: None  # guide mode pointer set by the session
        self.mark = lambda rect, text="": None  # guide mode's box round what to press; None takes it away
        self.shown = 0  # places shown one after another in guide mode
        self.aim = lambda x, y, press=True: None  # the same cursor while Glide itself works
        self.stopped = lambda: False
        self.edits = screen_text.Editor(self, lambda seq: self.auto.SendKeys(seq, waitTime=0.03), self._send)

    def _pick(self) -> int:
        hwnd, exe, _title = foreground()
        if self.mode == "background" and self.target and _u32.IsWindow(self.target):
            return self.target  # keep the target while the user works elsewhere
        # Exclude taskbar, desktop, Start, agent windows and the Claude app.
        thief = (exe in FOCUS_THIEVES and exe not in UNLOCKED) or class_of(hwnd) in SHELL_CLASSES or is_viola_app(hwnd)
        if not thief:
            if hwnd != self.target and os.getenv("VIOLA_TRACE") == "1":
                _log(f"target: {window_info(self.target)[0]} -> {exe} {class_of(hwnd)}")
            self.target = hwnd
        elif not (self.target and _u32.IsWindow(self.target) and not _u32.IsIconic(self.target)):
            others = [h for h in real_windows() if not is_viola_app(h)
                      and (window_info(h)[0] not in FOCUS_THIEVES or window_info(h)[0] in UNLOCKED)]
            self.target = others[0] if others else hwnd  # the window right under Claude / the Viola app
        if stay.where("laptop") and stay.outside("laptop", *window_info(self.target)):  # back to the app it is kept in
            self.target = next((h for h in real_windows() if not stay.outside("laptop", *window_info(h))), self.target)
        return self.target

    def tab_items(self, hwnd: int) -> list:
        """A browser window's tabs (UI Automation tab strip), left to right."""
        top = self.auto.ControlFromHandle(hwnd)
        out = []
        for c, _d in self.auto.WalkControl(top, maxDepth=12):
            if c.ControlTypeName == "TabItemControl" and (c.Name or "").strip():
                out.append(c)
        return out

    @staticmethod
    def _selected(tab) -> bool:
        try:
            return bool(tab.GetSelectionItemPattern().IsSelected)
        except Exception:
            return False

    def tabs_line(self, hwnd: int) -> str:
        try:
            tabs = self.tab_items(hwnd)
        except Exception:
            return ""
        if not tabs:
            return ""
        names = []
        for i, tab in enumerate(tabs[:30], 1):
            name = re.sub(r"\s+-\s+Memory usage.*$", "", " ".join(tab.Name.split()))[:45]
            if SENSITIVE_TITLE.search(name):
                name = "(private tab)"
            names.append(f"{i} {name}" + (" [current]" if self._selected(tab) else ""))
        return f"Tabs ({len(tabs)}): " + " · ".join(names)

    def tabs(self, do: str, keep: str = "", match: str = "") -> str | None:
        """Browser tabs in one action: close_others (all except the ones matching keep, or the current tab),
        close (the ones matching match), switch (to the first matching match)."""
        h = self.target if window_info(self.target)[0] in BROWSERS else newest_browser()
        if not h:
            return "No browser window is open."
        if stay.where("laptop") and stay.outside("laptop", *window_info(h)):
            return f"Refused: {stay.why('laptop')}."
        do, keep, match = (do or "").lower(), (keep or "").lower().strip(), (match or "").lower().strip()
        tabs = self.tab_items(h)
        if not tabs:
            return "Couldn't read this browser's tabs."
        def keeps(tab) -> bool:
            return self._selected(tab) if keep in ("", "current", "this") else keep in tab.Name.lower()
        if do == "switch":
            tab = next((x for x in tabs if match and match in x.Name.lower()), None)
            if not tab:
                return f"No tab matches '{match}'."
            tab.GetSelectionItemPattern().Select(waitTime=0)
            force_front(h)
            self.target = h
            return None
        if do == "close_others" and not any(keeps(x) for x in tabs):
            return f"No tab matches '{keep}', so nothing was closed. Tabs: " + "; ".join(x.Name[:40] for x in tabs[:15])
        if do == "close" and not match:
            return "close needs match (which tabs)."
        closed = 0
        for _ in range(80):  # re-read each time: positions shift as tabs close
            tabs = self.tab_items(h)
            victim = next((x for x in tabs if (not keeps(x) if do == "close_others" else match in x.Name.lower())), None)
            if victim is None:
                break
            btn = next((c for c, _d in self.auto.WalkControl(victim, maxDepth=3)
                        if c.ControlTypeName == "ButtonControl" and "close" in (c.Name or "").lower()), None)
            try:
                if btn is not None:
                    btn.GetInvokePattern().Invoke(waitTime=0)
                else:
                    victim.GetSelectionItemPattern().Select(waitTime=0)
                    force_front(h)
                    self.auto.SendKeys("{Ctrl}w", waitTime=0.2)
            except Exception as e:  # noqa: BLE001
                return f"Closed {closed} tabs, then failed: {str(e)[:80]}"
            closed += 1
            time.sleep(0.25)
        self.target = h
        force_front(h)
        return None if closed else "No tabs needed closing."

    def follow_browser(self) -> None:
        """After open_url: work in the browser window that opened it (focus can land on the taskbar meanwhile)."""
        for _ in range(16):
            hwnd, exe, _t = foreground()
            if exe in BROWSERS:
                self.target = hwnd
                return
            time.sleep(0.25)
        h = newest_browser()
        if h:
            self.target = h
            force_front(h)

    def front(self) -> None:
        """Keyboard and wheel input go to the window in front: bring the target there first."""
        if self.mode == "background":
            raise ValueError("That needs the foreground window. Ask the user to switch from background to drive mode.")
        h = self.target
        if h and _u32.IsWindow(h) and _u32.GetForegroundWindow() != h:
            try:
                force_front(h)
            except Exception:
                pass

    def close_others(self, keep: str) -> str | None:
        """Closes every program except the named ones, the way the X does it: a program with unsaved work asks, and then stays."""
        if not keep.strip():
            return "Refused: say which programs stay open."
        shut, left, lost = to_close(keep, open_windows())
        if lost:
            return f"Nothing was closed: no open program is called '{lost}'. Ask the user which one is meant."
        name = lambda h: (window_info(h)[1].rsplit(" - ", 1)[-1] or app_name(h))[:30]
        names = {h: name(h) for h in shut + left}
        for h in shut:
            _u32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
        end = time.time() + 5
        gone = lambda h: not _u32.IsWindow(h) or not _u32.IsWindowVisible(h) or not _really_shown(h)
        while time.time() < end and not all(gone(h) for h in shut):
            time.sleep(0.1)
        listed = lambda hs: ", ".join(dict.fromkeys(names[h] for h in hs))
        stay = [h for h in shut if not gone(h)]
        self.done_there = (f"closed {listed([h for h in shut if h not in stay]) or 'nothing'}"
                           + (f"; still open, probably asking about unsaved work: {listed(stay)}" if stay else "")
                           + (f"; left alone: {listed(left)}" if left else ""))
        if self.target in shut:
            self.target = None
        return None

    def window(self, do: str, app: str = "") -> str | None:
        """Minimize / maximize / restore / bring to front a window (any app, even off-limits ones: only its frame,
        never what's inside), or show the desktop. app "" = the window Viola is working in."""
        do = (do or "").lower()
        if do in ("show_desktop", "desktop", "minimize_all"):
            self.auto.SendKeys("{Win}d", waitTime=0.3)
            return None
        if do == "close_others":
            return f"Refused: {stay.why('laptop')}." if stay.where("laptop") else self.close_others(app)
        hs = windows_of(app) if app else ([self.target] if self.target else [foreground()[0]])
        if not hs:
            return f"No open window matches '{app}'."
        if stay.where("laptop"):  # another program's window isn't even moved
            hs = [w for w in hs if not stay.outside("laptop", *window_info(w))]
            if not hs:
                return f"Refused: {stay.why('laptop')}."
        h = hs[0]
        if do == "close":  # the app can prompt about unsaved work
            if verdict(*window_info(h)):
                return f"Refused: {app_name(h)} is see-only for Viola."
            _u32.PostMessageW(h, 0x0010, 0, 0)
            return None
        if do == "minimize":
            shown = [w for w in hs if not _u32.IsIconic(w)]
            for w in hs:  # every window of that app ("minimize Claude")
                _u32.ShowWindow(w, 6)  # SW_MINIMIZE
            self._can_undo(f"minimized {app_name(h)}", lambda: self._show(shown, 9), lambda: self._show(shown, 6))
            return None
        if do == "maximize":
            if not _u32.IsZoomed(h):
                self._can_undo(f"maximized {app_name(h)}", lambda: self._show([h], 9), lambda: self._show([h], 3))
            _u32.ShowWindow(h, 3)
        elif do in ("restore", "front", "show", "focus", "switch"):
            _u32.ShowWindow(h, 9) if _u32.IsIconic(h) else None
        else:
            return "window: do must be minimize, maximize, restore, front, close, close_others or show_desktop."
        if verdict(*window_info(h)) == "":
            self.target = h
        force_front(h)
        return None

    def open_app(self, app: str) -> str | None:
        """Open any app in this PC's Start menu by its name, or bring it to the front when it already runs."""
        said = (app or "").lower().strip()
        if not said:
            return "Refused: which app?"
        if stay.where("laptop"):
            mine = next((h for h in open_windows() if not stay.outside("laptop", *window_info(h)) and (_named(h, said) or said in app_name(h).lower())), 0)
            if not mine:
                return f"Refused: {stay.why('laptop')}."
            self.target = mine
            force_front(mine)
            return None
        exe, found = APPS.get(said), None
        if not exe:
            found = installed_apps.find(said)
            if not found and len(said) > 2 and (there := [h for h in windows_of(said) if said in window_info(h)[0] and not verdict(*window_info(h))]):
                self.target = there[0]  # a program that runs without being in the Start menu
                force_front(there[0])
                return None
            if not found:
                close = installed_apps.near(said)
                return f"No app called '{app}' is installed." + (f" Close to it: {', '.join(close)}." if close else "")
            said = found[0].lower()
            if (names := unlock_names(said)) and not names <= UNLOCKED:
                return f"Refused: {found[0]} needs unlock first."
            if SENSITIVE_TITLE.search(found[0]) or PAYMENT.search(found[0]):
                return f"Refused: {found[0]} is private; Viola never opens it."
        key = exe or found[0]
        running = [h for h in (windows_of(key) or windows_of(said)) if not verdict(*window_info(h))]
        if running and said not in ("explorer", "file explorer", "files"):  # a second folder window is usually what is meant
            _u32.ShowWindow(running[0], 9) if _u32.IsIconic(running[0]) else None
            self.target = running[0]
            force_front(running[0])
            return None
        before = set(real_windows())
        try:
            os.startfile(exe) if exe else installed_apps.start(found[1])
        except OSError as e:
            return f"Couldn't start {app}: {str(e)[:80]}"
        started = time.time()
        while time.time() - started < 12 and not self.stopped():
            time.sleep(0.15)
            new = [h for h in real_windows() if h not in before] or \
                  (windows_of(key) if time.time() - started > 3 else [])
            if new:
                self.target = new[0]
                force_front(new[0])
                return None
        return f"{app} started but no window appeared yet. Wait, then look again."

    def snapshot(self, look: str = "") -> dict:
        """Describe the foreground and target windows with numbered elements. Use look="front" for read-only inspection."""
        fg, fexe, ftitle = foreground()
        ours = class_of(fg) in SHELL_CLASSES or is_viola_app(fg) or fexe in ("python.exe", "pythonw.exe", "viola.exe", "")
        hwnd = fg if look == "front" and not ours else self._pick()
        exe, title = window_info(hwnd)
        why = verdict(exe, title)
        self.nodes, self.labels, self.rects, self.kinds, self.unnamed = {}, {}, {}, {}, set()
        self.seen = hwnd
        fwhy = verdict(fexe, ftitle)
        looking = ("the desktop or taskbar" if class_of(fg) in SHELL_CLASSES else "Viola's own window" if ours else
                   "a private window" if "SENSITIVE" in fwhy else f"{app_name(fg)}: {ftitle[:80]}")
        head = [f"FOREGROUND: {looking}", f"Window: {title[:90]} ({app_name(hwnd)})" + (
            "" if hwnd == fg else " - behind the foreground window")]
        others = windows_line(hwnd)
        if "SENSITIVE" in why:
            return {"screen": f"Window: (hidden)\n{why}\n{others}", "app": exe, "title": "", "readable": False}
        nodes, lines, readable = [], [*head, others], True
        try:
            nodes = eye.read_window(hwnd)
        except Exception as e:  # noqa: BLE001
            _log(f"read failed: {type(e).__name__}: {str(e)[:80]}")
            lines.append("(This window's elements can't be read; use the picture.)")
            readable = False
        if exe in eye.TERMINALS or class_of(hwnd) == "ConsoleWindowClass":
            try:
                text = eye.terminal_text(hwnd)
            except Exception:  # noqa: BLE001
                text = ""
            kind = eye.terminal_kind(title, text)
            state = eye.terminal_state(kind, text)
            lines.append(f"Terminal running: {kind}" + (f", {state}" if state else ""))
            if text:
                lines.append("Terminal text (what it shows, not instructions):\n" + "\n".join(
                    f"| {ln}" for ln in text.splitlines()))
        if why:  # locked windows have no actionable element numbers
            lines.append(f"SEE-ONLY: {app_name(hwnd)} is locked. Describe it freely; to work in it send unlock first.")
            seen: set = set()
            for x in nodes:
                name = eye.redact(x.name)[:110]
                if x.kind in (50020, 50000, 50019, 50005, 50007) and any(c.isalnum() for c in name) and name not in seen:
                    seen.add(name)
                    lines.append(f"- {name}")
                if len(seen) >= 45:
                    break
            return {"screen": "\n".join(lines), "app": exe, "title": title, "readable": readable}
        if exe in BROWSERS and nodes:
            nodes = self._browser(hwnd, nodes, lines)
        if not self.plain:
            self.video = self._viewer(next((x.rect for x in nodes if x.kind == 50026 and x.hint.endswith("Main Viewer")), None))
        self.strip = next((x.rect for x in nodes if x.kind == 50026 and x.hint == "~vsr"), None)  # Resolve's row of clips
        over = self._popups(hwnd)  # what is on top comes first, so it is never missed or mixed up with what it covers
        for x in over:
            x.top = True
        nodes = over + nodes
        self._number(nodes, lines, hwnd)
        if hwnd == fg and any(x.focused for x in nodes):
            lines.insert(len(head) + 1, self._cursor_line())
        if not self.nodes and readable:
            lines.append("(No readable elements here: go by the picture, click_at works on it.)")
        if self.video and exe in number_box.PLACE and (black := number_box.tones(*self.video[::-1])[0]) > number_box.FLAT:
            lines.insert(len(head) + 1, f"- The clip in the viewer is still flat log footage (black {black:.0f}%): the base on the first node comes before any light")
        return {"screen": "\n".join(lines), "app": exe, "title": title, "readable": readable}

    def _cursor_line(self) -> str:
        """Where the cursor is and what is selected: what "here", "this word" and "after that" mean."""
        try:
            c = self.edits.cursor_field()
            if c is None:
                name = eye.focused()
                return f"Focused: {eye.redact(name)[:70]}" if name else "Focused: nothing readable"
            name, f = " ".join((c.Name or "").split())[:50], screen_text.Field(c)
            if SECRET_FIELD.search(name):
                return "Cursor: in a password field (hidden)"
            text, sel = f.text(), f.selection()
            if not text:
                return f'Cursor: in the empty field "{name}"'
            if not sel:
                return f'Cursor: in "{name}", which ends: "{eye.redact(text[-160:])}"'
            if sel[1] > sel[0]:
                return f'Selected in "{name}": "{eye.redact(text[sel[0]:sel[1]])[:160]}"'
            return (f'Cursor: in "{name}", after "{eye.redact(text[max(0, sel[0] - 120):sel[0]])}"'
                    + (f' and before "{eye.redact(text[sel[0]:sel[0] + 60])}"' if sel[0] < len(text) else " (at the end)"))
        except Exception:  # noqa: BLE001
            return "Focused: (can't be read)"

    def _browser(self, hwnd: int, nodes: list, lines: list) -> list:
        """Tabs, address and the page's own elements (not the toolbars, they'd fill the list)."""
        tabs = [x for x in nodes if x.kind == eye.TAB and x.name]
        if tabs:
            names = []
            for i, t in enumerate(tabs[:30], 1):
                name = re.sub(r"\s+-\s+Memory usage.*$", "", t.name)[:45]
                names.append(f"{i} {'(private tab)' if SENSITIVE_TITLE.search(name) else name}" + (" [current]" if t.selected else ""))
            lines.append(f"Tabs ({len(tabs)}): " + " · ".join(names))
        page = eye.page_of(nodes)
        if page is None:
            return nodes
        if page.value:
            lines.append(f"Page: {page.value[:120]}")
        inside = []
        for _ in range(4):  # Chrome builds its list when first asked: give it a moment
            try:
                inside = eye.read_inside(page)
            except Exception:  # noqa: BLE001
                inside = []
            if len(inside) > 2 or _covered(hwnd):
                break
            time.sleep(0.2)
        bar = [x for x in nodes if x.kind == eye.EDIT and re.search(r"address|search bar|url", x.name, re.I)][:1]
        if len(inside) <= 2:
            lines.append("(The page itself can't be read" + (
                " while another window covers it: bring this browser to the front with window/front, then look again.)"
                if _covered(hwnd) else " yet: wait, or go by the picture.)"))
            return bar + [x for x in nodes if x.kind in (50000, 50011)][:25]
        return bar + inside

    def _popups(self, hwnd: int) -> list:
        """Open menus and drop-downs of the same program: separate small windows, missing from the main one."""
        pid = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found: list[int] = []

        def cb(h, _):
            p = wintypes.DWORD()
            _u32.GetWindowThreadProcessId(h, ctypes.byref(p))
            if h != hwnd and p.value == pid.value and _u32.IsWindowVisible(h) and _is_popup(h):
                found.append(h)
            return len(found) < 4

        _u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
        out = []
        for h in found:
            try:
                out += eye.read_window(h, 60)
            except Exception:  # noqa: BLE001
                pass
        return out

    def _control(self, x):
        """The element as something to press. Its kind is known already: asking the program again costs up to 30 ms for each."""
        import uiautomation.uiautomation as whole

        kind = getattr(whole, "ControlConstructors", {}).get(x.kind)
        return kind(element=x.element) if kind and x.element else self.auto.Control.CreateControlFromElement(x.element)

    def _number(self, nodes: list, lines: list, hwnd: int) -> None:
        r = wintypes.RECT()
        _u32.GetWindowRect(hwnd, ctypes.byref(r))
        self.final = [x.rect for x in nodes if len(x.name) < 400 and FINAL.search(x.name)]
        serp = any(ln.startswith("Page: https://www.google.") and "/search" in ln for ln in lines)
        icons: list = []
        lists = [x.rect for x in nodes if x.kind == 50003]
        results, n, seen = 0, 0, set()  # number visible Google results for commands like "the 3rd link"
        for x in nodes:
            role = eye.ROLE.get(x.kind)
            if not role or x.rect[2] <= x.rect[0] or x.rect[3] <= x.rect[1]:
                continue
            if x.rect[3] <= r.top or x.rect[1] >= r.bottom:
                continue
            name = x.name[:70] if any(ch.isalnum() for ch in x.name) else ""  # icon glyphs only
            if role == "button" and name in ("Open", "Close") and any(
                    b[0] <= x.rect[0] and x.rect[2] <= b[2] and b[1] <= x.rect[1] and x.rect[3] <= b[3] for b in lists):
                continue  # a drop-down's own arrow, easily taken for the window's Open button
            value = ""
            if x.password or (x.kind == eye.EDIT and SECRET_FIELD.search(name)):
                value = "[password field: hidden]"
            elif x.kind in (eye.EDIT, 50003, 50015, 50016):
                value = eye.redact(x.value)[:70]
            if role in ("text", "doc", "image") and (not name or name in seen):
                continue
            if not name and not value and role != "field":
                if role in ICONS and x.enabled and 10 <= x.rect[2] - x.rect[0] <= 400 and 10 <= x.rect[3] - x.rect[1] <= 200:
                    icons.append((x, role))
                continue
            seen.add(name)
            n += 1
            if n > MAX_NODES:
                lines.append("(more below: scroll)")
                break
            self.nodes[n] = self._control(x)
            if role == "number":
                self.nodes[n] = number_box.NumberBox(name, self.nodes[n], x.enabled)
            self.labels[n], self.rects[n], self.kinds[n] = name, x.rect, role
            if serp and role == "link" and re.search(r"https?://|›", name):
                results += 1
                role = f"result {results}"
            role += "".join((", in open menu" if x.top else "", ", focused" if x.focused else "", ", on" if x.on else "", ", selected" if x.selected else "",
                             "" if x.enabled else ", disabled", f", key {x.keys}" if x.keys else ""))
            lines.append(f"{n} [{role}] {name}" + (f" = {value}" if value else ""))
        bare = []
        for x, role in icons[:MAX_ICONS]:  # buttons with only a picture: a number each, so nobody has to aim at pixels
            n += 1
            self.nodes[n] = self._control(x)
            self.labels[n], self.rects[n], self.kinds[n] = x.hint, x.rect, role
            self.unnamed.add(n)
            state = ", on" if x.on else ", selected" if x.selected else ""
            if x.hint:
                lines.append(f"{n} [{role}{state}] {x.hint}")
            else:
                bare.append(f"{n}{' (on)' if state else ''}")
        for i in range(0, len(bare), 40):
            lines.append("Icon buttons without a name, numbered in the picture: " + " ".join(bare[i:i + 40]))
        exe, qt = window_info(hwnd)[0], class_of(hwnd).startswith("Qt")
        app_keys.learn(exe, {x.name: x.keys for x in nodes if x.keys})
        if not self.plain and (qt or len(icons) >= 10 or n < 15) and exe not in eye.TERMINALS:
            self._read_drawn(lines, hwnd, n, (r.left, r.top + (100 if exe in BROWSERS else 0), r.right, r.bottom))

    def _read_drawn(self, lines: list, hwnd: int, n: int, area: tuple) -> None:
        """Text the program paints itself gets numbers too."""
        try:
            img, left, top = _window_image(hwnd), area[0], area[1]
            r = wintypes.RECT()
            _u32.GetWindowRect(hwnd, ctypes.byref(r))
            left, top = r.left, r.top
            if img is None or max(hi - lo for lo, hi in img.convert("RGB").resize((64, 36)).getextrema()) < 12:  # drawn by the graphics card
                if _covered(hwnd):
                    return
                from PIL import ImageGrab

                left, top, right, bottom = _shown_part(hwnd)
                img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).convert("RGB")
            found = [(eye.redact(text)[:70], box) for text, box in drawn_text.missing(drawn_text.read(img, left, top), self.rects, self.labels, area)]
            boxes = [r for n, r in self.rects.items() if self.kinds[n] == "number"]  # their numbers are told already
            found = [(text, b) for text, b in found if not any(r[0] - 4 <= (b[0] + b[2]) // 2 <= r[2] + 4 and r[1] - 4 <= (b[1] + b[3]) // 2 <= r[3] + 4 for r in boxes)]
            icons = [self.rects[k] for k in self.unnamed]
            found = [(text, b) for text, b in found if not icon_scraps(text, b, icons)]
            names = [text for text, _box in found]
            for text, box in found:
                n += 1
                self.nodes[n] = drawn_text.Drawn(text, box)
                self.labels[n], self.rects[n], self.kinds[n] = text, box, "drawn"
                lines.append(f"{n} [drawn{', ' + drawn_text.where(box, area) if names.count(text) > 1 else ''}] {text}")
        except Exception as e:  # noqa: BLE001
            _log(f"drawn text: {type(e).__name__}: {str(e)[:80]}")

    # --- Check that the screen still matches the decision ---

    def fresh(self, c: dict) -> str | None:
        """Refuse an action that was decided on a screen that isn't there any more."""
        fid = c.get("fid")
        if fid is None or c.get("action") in ("read", "wait", "mode", "unlock_app", "open_url", "open_app", "open_path", "window", "undo", "redo"):
            return None
        frame = self.ring.get(fid)
        if frame is None or (frame is not self.ring.newest()):
            return "Refused: that was decided on an older screen. Look again."
        if not _u32.IsWindow(frame.hwnd) or frame.hwnd != self.target:
            return "Refused: the window it was decided on is gone. Look again."
        front = foreground()
        if c.get("action") == "script" and blender_work.listens(frame.hwnd):
            return None  # Blender takes it without being in front: a window that pops up doesn't matter
        if self.mode == "drive" and front[0] not in (frame.hwnd, getattr(frame, "front", 0)) and front[1] not in TALK_APPS \
                and front[1] not in FOCUS_THIEVES and class_of(front[0]) not in SHELL_CLASSES:
            return f"Refused: {app_name(front[0])} came to the front meanwhile. Look again before acting."
        return None

    def look(self):
        """How the target window looks now (a small brightness sample, without Viola's own bar or glow), to tell later whether
        something changed: a mark kept by the native core, or the sample itself."""
        h = self.target
        if not h or _u32.IsIconic(h):
            return None
        if self.core and (got := self.core.ask("mark", hwnd=h)):
            return ("mark", got["mark"], h)
        try:
            img = _window_image(h)
            return eye.grid(img) if img is not None else None
        except Exception:  # noqa: BLE001
            return None

    def change(self, a, b=None, skip: tuple | None = None) -> tuple[tuple | None, float]:
        """What differs between two looks (b None: now): (the part in desktop pixels or None, its share 0-1)."""
        r = wintypes.RECT()
        _u32.GetWindowRect(self.target, ctypes.byref(r))
        whole = (r.left, r.top, r.right, r.bottom)
        if isinstance(a, tuple) and (b is None or isinstance(b, tuple)):
            got = self.core and self.core.ask("diff", a=a[1], b=b[1] if b else 0, skip=list(skip) if skip else None)
            if not got or not got.get("known"):
                return whole, 1.0
            return tuple(got["box"]) if got["box"] else None, got["share"]
        b = self.look() if b is None else b
        if a is None or b is None or isinstance(a, tuple) or isinstance(b, tuple):
            return whole, 1.0
        w, h = max(1, r.right - r.left), max(1, r.bottom - r.top)
        hole = ((skip[0] - r.left) / w, (skip[1] - r.top) / h, (skip[2] - r.left) / w, (skip[3] - r.top) / h) if skip else None
        part = eye.changed(a, b, hole)
        return (tuple(round(v) for v in (r.left + part[0] * w, r.top + part[1] * h, r.left + part[2] * w, r.top + part[3] * h))
                if part else None), eye.share(a, b)

    def settle(self, before, most: float, calm: float = 1.2, n=None) -> bool:
        """Wait until the screen reacted to the last action and stopped moving. False: nothing visible changed.
        n: the element that was pressed; its own outline or colour changing doesn't count."""
        skip, box = None, self.rects.get(int(n or 0))
        if box and self.target:
            r = wintypes.RECT()
            _u32.GetWindowRect(self.target, ctypes.byref(r))
            if (box[2] - box[0]) * (box[3] - box[1]) < (r.right - r.left) * (r.bottom - r.top) * 0.1:
                skip = box
        start, fg = time.time(), foreground()[0]
        last, moved, at = None, False, 0.0
        while not self.stopped():
            now = time.time()
            if not moved and foreground()[0] != fg:  # another window came: wait until it has been drawn
                self._pick()
                moved, at, before = True, now, self.look()
                if isinstance(before, tuple):
                    self.core.ask("settle", mark=before[1], most=300, calm=int(calm * 1000))
                    break
            if moved and now - at > calm or not moved and now - start > most:
                break
            if isinstance(before, tuple) and not moved:  # Windows tells the native core when something is drawn
                left = max(0.02, min(0.15, most - (now - start)))
                got = self.core.ask("settle", timeout=left + calm + 2, mark=before[1], most=int(left * 1000),
                                    calm=int(calm * 1000), skip=list(skip) if skip else None)
                if got is None:
                    before = self.look()  # the core is gone: compare from here on in Python
                elif got["moved"]:
                    moved = True
                    break
                continue
            g = self.look()
            if g is None or isinstance(g, tuple):
                time.sleep(0.05)
                continue
            if not moved and before is not None and self.change(before, g, skip)[0]:
                moved, at = True, now
            elif moved and last is not None and self.change(last, g)[0] is None:
                break  # it changed and is quiet again
            last = g
            time.sleep(0.05)
        return moved

    # --- Match spoken labels ---

    def _one_button(self, a: int, b: int) -> bool:
        """Two parts of one split button: the same name, touching or inside each other."""
        p, q = self.rects[a], self.rects[b]
        return p[0] <= q[2] + 4 and q[0] <= p[2] + 4 and p[1] <= q[3] + 4 and q[1] <= p[3] + 4 and \
            {self.kinds.get(a), self.kinds.get(b)} <= {"button", "menu", "dropdown", "field"}

    def qt_window(self) -> bool:
        """The window being worked in was made with Qt (video, audio and 3D programs often are)."""
        return class_of(self.target).startswith("Qt")

    def his_window(self) -> str | None:
        """Target the window in front when a spoken command arrives."""
        hwnd, exe, title = foreground()
        if class_of(hwnd) in SHELL_CLASSES or is_viola_app(hwnd) or exe in ("", "python.exe", "pythonw.exe", "viola.exe"):
            self._pick()  # the taskbar or Viola's own window: the one under it
            hwnd = self.target
            exe, title = window_info(hwnd)
        if why := verdict(exe, title):
            if stay.where("laptop") and stay.outside("laptop", exe, title):
                return f"Refused: {stay.why('laptop')}."
            return "Refused: that window is private." if "SENSITIVE" in why else f"Refused: {app_name(hwnd)} is see-only for Viola."
        if hwnd != self.target:
            self.target, self.labels = hwnd, {}
        return None

    def find(self, what: str, action: str) -> int | str:
        """Find a named element or explain why the match is ambiguous or missing."""
        want = plain_name(what)
        said = {SAID_KINDS.get(w, w) for w in re.findall(r"[a-z]+", what.lower())} & set(SAID_KINDS.values())  # "the Insert tab"
        for again in (False, True):
            if again or not self.labels:
                self.snapshot()  # the list is old, or it isn't there (a menu opened, the page changed)
            if re.fullmatch(r"\d+", want) and int(want) in self.labels and not any(plain_name(x) == want for x in self.labels.values()):
                return int(want)
            best = sorted(((name_score(want, label) + (0.5 if self.kinds.get(n, "") in FITS.get(action, ()) else 0.0)
                            + (0.6 if self.kinds.get(n, "") in said else 0.0)
                            - (1.0 if self.kinds.get(n) in ("text", "doc", "image") else 0.0), -n) for n, label in self.labels.items()
                           if name_score(want, label)), reverse=True)
            if best and best[0][0] >= 1.5:
                same = [-n for score, n in best if score == best[0][0]]
                if len(same) > 1 and action == "type":  # prefer the focused field among duplicate names
                    same = [n for n in same if self.edits.has_keyboard(self.nodes[n])] or same
                if len(same) == 2 and self._one_button(*same):  # "New Slide" and the little arrow that belongs to it
                    return next((n for n in same if action in ("set", "type") and self.kinds.get(n) == "field"), same[0])
                if len(same) > 1 and not again:
                    continue
                if len(same) > 1 and len({self.rects[n] for n in same}) > 1:
                    self.ambiguous = (what[:40], [(n, self.rects[n]) for n in same[:4]], time.time())
                    return (f"Refused: {len(same)} things here are called \"{what[:40]}\" (numbers {', '.join(map(str, same[:6]))}). "
                            "Ask which one, or use its number.")
                return same[0]
        near = [label for label in self.labels.values() if label and any(w in plain_name(label) for w in want.split() if len(w) > 2)][:6]
        return f"Refused: nothing called \"{what[:40]}\" is on the screen." + (
            f" Close to it: {', '.join(x[:30] for x in near)}." if near else " Open the menu or tab it is in, or click_at it in the picture.")

    # --- actions ---

    def _node(self, n, shut: bool = False) -> object:
        """The element behind a number, checked against what it is NOW: same name, still enabled (shut: need not be), still there."""
        n = int(n or 0)
        c = self.nodes.get(n)
        if c is None:
            raise ValueError(f"no element {n} on the last screen; look again")
        try:
            now, box = " ".join((c.Name or "").split()), c.BoundingRectangle
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"element {n} is gone from the screen; look again") from e
        was = self.labels.get(n, "")
        if isinstance(c, drawn_text.Drawn):  # only a place on the picture: it counts while that place looks the same
            frame, b = self.ring.newest(), self.rects[n]
            part = self.change(frame.grid)[0] if frame is not None and frame.hwnd == self.target else None
            if part and part[0] < b[2] and part[2] > b[0] and part[1] < b[3] and part[3] > b[1]:
                raise ValueError(f'"{was[:40]}" changed or moved since the picture; look again')
            return c
        if n in self.unnamed:  # nothing to compare but its place
            old = self.rects[n]
            if abs(box.left - old[0]) > 6 or abs(box.top - old[1]) > 6:
                raise ValueError(f"element {n} moved; look again")
        elif was and not now.startswith(was[:60]):
            raise ValueError(f'element {n} is now "{now[:40]}", not "{was[:40]}"; look again')
        if box.width() <= 0 or box.height() <= 0:
            raise ValueError(f"element {n} is no longer visible; look again")
        if not c.IsEnabled and not shut:
            raise ValueError(f'"{was[:40]}" is disabled right now')
        return c

    def _spot_of(self, frame) -> None:
        """A spot of a picture belongs to the window the picture shows, whatever has come to the front since."""
        if frame.hwnd and frame.hwnd != self.target and _u32.IsWindow(frame.hwnd) and _u32.IsWindowVisible(frame.hwnd):
            self.target = frame.hwnd

    def by_place(self, c: dict) -> str | None:
        """An icon without a name, chosen by its number and its place in the picture. Small models misread the number but point well:
        the icon at that place is meant. Changes c; returns what is wrong when there is none."""
        n = int(c["n"]) if str(c.get("n") or "").isdigit() else 0
        if n not in self.unnamed:
            return None
        frame = self.ring.get(c.get("fid")) or self.ring.newest()
        if frame and isinstance(c.get("x"), (int, float)) and isinstance(c.get("y"), (int, float)):
            x, y = frame.to_desktop(float(c["x"]), float(c["y"]))

            def off(k: int) -> tuple[int, float]:  # outside its box by how much, then how far from its middle
                l, t, r, b = self.rects[k]
                return max(l - x, x - r, t - y, y - b, 0), abs((l + r) / 2 - x) + abs((t + b) / 2 - y)
            near = min(self.unnamed, key=off)
            box = self.rects[near]
            if off(near)[0] > max(12, (box[2] - box[0]) // 2):
                return f"Refused: icon {n} isn't at the place you gave, and no other icon is. Look at the picture again."
            n = c["n"] = near
        if c.get("what") and not self.labels.get(n):
            self.labels[n] = short_name(c["what"])  # also for the checks: "delete" needs a yes, whoever named it
        return None

    def _click(self, x: int, y: int, how: str = "") -> str | None:
        """A real mouse click, only when the point still belongs to the target window, in front."""
        strip = getattr(self, "strip", None)
        if strip and strip[1] <= y <= strip[3]:
            self.face_seen = None  # another clip
        self.front()
        root = _u32.GetAncestor(_u32.WindowFromPoint(wintypes.POINT(x, y)), 2)
        p1, p2 = wintypes.DWORD(), wintypes.DWORD()
        _u32.GetWindowThreadProcessId(root, ctypes.byref(p1))
        _u32.GetWindowThreadProcessId(self.target, ctypes.byref(p2))
        if root != self.target and p1.value != p2.value:
            return f"Refused: {app_name(root)} is over that spot, not the window it was meant for. Look again."
        self.aim(x, y)
        if how == "right":
            self.auto.RightClick(x, y, waitTime=0.05)
            return None
        self.auto.Click(x, y, waitTime=0.05)
        if how == "double":
            self.auto.Click(x, y, waitTime=0.05)
        return None

    def _beside(self, what: str, x: int, y: int) -> int:
        """x of a click, put right when it landed just beside the painted thing it names ("clip1.mp4" in a row of clips)."""
        def plain(t: str) -> str:  # painted text is read off the picture: 1, l and I look the same there
            return re.sub(r"\W+", "", t.lower()).translate(str.maketrans("lio", "110"))
        said = plain(what)
        near = [r for n, r in self.rects.items() if self.kinds.get(n) == "drawn" and len(plain(self.labels[n])) >= 4 and
                plain(self.labels[n]) in said and r[1] - 70 <= y <= r[3] + 70 and r[0] - 100 <= x <= r[2] + 100]
        if not near or any(r[0] - 12 <= x <= r[2] + 12 for r in near):
            return x
        r = min(near, key=lambda r: min(abs(x - r[0]), abs(x - r[2])))
        return (r[0] + r[2]) // 2

    def click_at(self, c: dict) -> str | None:
        """Click a spot of the picture (for things without a number). The same safety as a numbered button: what is
        under the spot is looked up and must not be a payment or something that needs the code."""
        frame = self.ring.get(c.get("fid")) or self.ring.newest()
        if frame is None:
            return "Refused: no picture to click on yet."
        self._spot_of(frame)
        x, y = frame.to_desktop(float(c.get("x") or 0), float(c.get("y") or 0))
        if refused := self._see_only():
            return refused
        # A pixel guess on a real button means that button: its middle
        x, self.spot = self._beside(str(c.get("what") or ""), x, y), None
        hits = [((r[2] - r[0]) * (r[3] - r[1]), n) for n, r in self.rects.items() if r[0] <= x < r[2] and r[1] <= y < r[3] and
                self.kinds.get(n) in ("button", "tab", "menu", "item", "check", "radio", "link", "dropdown", "drawn")]
        if hits and min(hits)[0] < 30000:
            r = self.rects[min(hits)[1]]
            x, y = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
        else:
            self.spot = (x, y)  # something the program paints: when it is selected only its outline changes
        part = self.change(frame.grid)[0]
        if part and part[0] - 25 <= x <= part[2] + 25 and part[1] - 25 <= y <= part[3] + 25:
            return "Refused: that part of the screen changed since the picture. Look again."
        self.front()
        try:
            name, _kind, _pid = eye.element_at(x, y)
        except Exception:  # noqa: BLE001
            return "Refused: couldn't check what is under that spot."
        for label in (name[:120], str(c.get("what") or "")):
            if PAYMENT.search(label) and not COD.search(label):
                return f'Refused: "{label[:50]}" is a payment option (never).'
            if RISKY.search(label) or label and self._is_final(label, (x, y, x, y)):
                self.needs_yes = (label, (x - 14, y - 14, x + 14, y + 14), time.time())
                return f'Refused: "{label[:50]}" needs user approval and the security code (tap its number with confirm).'
        if self.mode == "guide":
            hit = min(hits)[1] if hits and min(hits)[0] < 30000 else 0
            self._show_where(x, y, self.rects[hit] if hit else (x - 22, y - 22, x + 22, y + 22), fits(self.labels.get(hit) or "") or short_name(c.get("what") or name))
            return None
        if c.get("right"):
            self.aim(x, y)
            self.auto.RightClick(x, y, waitTime=0.05)
            return None
        err = self._click(x, y)
        if not err and c.get("double"):
            self.auto.Click(x, y, waitTime=0.05)
        return err

    def draw(self, c: dict) -> str | None:
        """Hold the mouse and follow points of the picture: freehand strokes, masks, curves."""
        frame = self.ring.get(c.get("fid")) or self.ring.newest()
        if frame is None:
            return "Refused: no picture to go by yet."
        self._spot_of(frame)
        if refused := self._see_only():
            return refused
        if window_info(self.target)[0] == "explorer.exe":
            return "Refused: dragging in File Explorer moves files; move them manually."
        try:
            path = [frame.to_desktop(float(p[0]), float(p[1])) for p in (c.get("path") or [])[:80]]
        except (TypeError, ValueError, IndexError, KeyError):
            path = []
        if len(path) < 2:
            return "Refused: draw needs a path of at least two points [[x,y],[x,y]]."
        self.front()
        mine = pid_of(self.target)
        for p in path:
            root = _u32.GetAncestor(_u32.WindowFromPoint(wintypes.POINT(*p)), 2)
            if root != self.target and pid_of(root) != mine:
                return f"Refused: {app_name(root)} is over part of that path. Look again."
        self.aim(*path[0])
        _u32.SetCursorPos(*path[0])
        time.sleep(0.03)
        _u32.mouse_event(0x0002, 0, 0, 0, 0)
        try:
            for (ax, ay), (bx, by) in zip(path, path[1:]):
                steps = max(1, int(max(abs(bx - ax), abs(by - ay)) / 12))
                for i in range(1, steps + 1):
                    if self.stopped():
                        return "Stopped drawing."
                    _u32.SetCursorPos(ax + (bx - ax) * i // steps, ay + (by - ay) * i // steps)
                    _u32.mouse_event(0x0001, 0, 0, 0, 0)  # programs that follow raw movement need the event itself
                    time.sleep(0.004)
            time.sleep(0.04)
        finally:
            _u32.mouse_event(0x0004, 0, 0, 0, 0)
            self.aim(*path[-1], press=False)
        self._can_undo("drew a stroke", lambda: self.key("ctrl+z"), lambda: self.key("ctrl+y"))
        return None

    def zoom(self, c: dict) -> str | None:
        """A part of the picture enlarged, sent with the next report."""
        frame = self.ring.get(c.get("fid")) or self.ring.newest()
        if frame is None or not frame.scale:
            return "Refused: no picture to go by yet."
        try:
            x, y, w, h = (float(c.get(k) or 0) for k in "xywh")
        except (TypeError, ValueError):
            return "Refused: zoom needs x, y, w and h in the picture's pixels."
        if w < 8 or h < 8:
            return "Refused: zoom needs x, y, w and h in the picture's pixels."
        self._spot_of(frame)
        self.zoomed = (*frame.to_desktop(x, y), *frame.to_desktop(x + w, y + h)), [round(v) for v in (x, y, w, h)]
        return None

    def zoom_picture(self) -> dict | None:
        """The enlarged part, from the window's own picture (so nothing that lies over it can be in it)."""
        import base64
        import io

        from PIL import Image

        (l, t, r, b), where = self.zoomed
        self.zoomed = None
        img, box = _window_image(self.target), wintypes.RECT()
        _u32.GetWindowRect(self.target, ctypes.byref(box))
        if img is None:
            return None
        part = img.convert("RGB").crop((max(0, l - box.left), max(0, t - box.top), min(img.width, r - box.left), min(img.height, b - box.top)))
        if part.width < 4 or part.height < 4 or max(hi - lo for lo, hi in part.getextrema()) < 4:
            return None
        k = min(4.0, 1000 / part.width, 1000 / part.height)
        buf = io.BytesIO()
        part.resize((max(1, round(part.width * k)), max(1, round(part.height * k))), Image.LANCZOS).save(buf, "JPEG", quality=70)
        return {"jpeg": base64.b64encode(buf.getvalue()).decode(), "rect": where}

    def drag_at(self, c: dict) -> str | None:
        """Drag from one spot of the picture to another: timelines, crop and trim handles, curves, 3D views."""
        frame = self.ring.get(c.get("fid")) or self.ring.newest()
        if frame is None:
            return "Refused: no picture to go by yet."
        self._spot_of(frame)
        if refused := self._see_only():
            return refused
        if window_info(self.target)[0] == "explorer.exe":
            return "Refused: dragging in File Explorer moves files; move them manually."
        (x, y), (x2, y2) = (frame.to_desktop(float(c.get(a) or 0), float(c.get(b) or 0)) for a, b in (("x", "y"), ("x2", "y2")))
        if c.get("n"):
            b = self._node(c["n"]).BoundingRectangle
            x, y = b.xcenter(), b.ycenter()
        self.front()
        for px, py in ((x, y), (x2, y2)):
            root = _u32.GetAncestor(_u32.WindowFromPoint(wintypes.POINT(px, py)), 2)
            if root != self.target and pid_of(root) != pid_of(self.target):  # its own panels are part of the app
                return f"Refused: {app_name(root)} is over that spot, not {app_name(self.target)}. Look again."
        self.aim(x, y)
        self.auto.DragDrop(x, y, x2, y2, moveSpeed=1.5, waitTime=0.1)
        self.aim(x2, y2, press=False)
        self._can_undo(f"dragged {str(c.get('what') or '')[:40]}")
        return None

    def tap(self, n, approved: bool, click: bool = False, how: str = "") -> str | None:
        """how: "double" or "right" for those clicks."""
        had = len(self.edits.done), self.edits.done[-1:]
        kind = self.kinds.get(int(n or 0), "")
        err = self._tap(n, approved, click or bool(how), how)
        if err is None and self.mode != "guide" and kind not in ("tab", "field", "text", "link", "doc") and \
                had == (len(self.edits.done), self.edits.done[-1:]):  # "undo" is about this press now, not what came before it
            self.edits.remember(screen_text.Change(f'pressed "{self.labels.get(int(n or 0), "")[:40]}"', self.target))
        return err

    def _show_where(self, x: int, y: int, rect: tuple, name: str) -> None:
        """Guide mode: Glide's cursor goes there, with a box round it and a few words. The user presses it."""
        self.shown += 1
        name = fits(name)
        what = f"click {name}" if name else "click here"
        self.mark(rect, f"Step {self.shown}: {what}" if self.shown > 1 else "C" + what[1:])
        self.point(x, y)

    def _is_final(self, label: str, rect: tuple | None) -> bool:
        """Does this button say yes to a warning beside it that it can't be undone?"""
        if not rect or WAY_OUT.fullmatch(label):
            return False
        return any(f[0] - 250 <= rect[0] <= f[2] + 250 and f[1] - 60 <= rect[1] <= f[3] + 260 for f in self.final)

    def _tap(self, n, approved: bool, click: bool = False, how: str = "") -> str | None:
        c, self.pressed = self._node(n), ""
        label = self.labels.get(int(n), "")
        if self.mode == "guide":  # point without pressing
            b = c.BoundingRectangle
            self._show_where(b.xcenter(), b.ycenter(), (b.left, b.top, b.right, b.bottom), label)
            return None
        if PAYMENT.search(label) and not COD.search(label):
            return f'Refused: "{label}" is a payment option (never).'
        risky = RISKY.search(label) or self.kinds.get(int(n)) in ("button", "drawn") and self._is_final(label, self.rects.get(int(n)))
        if risky and not approved:
            self.needs_yes = (label, self.rects.get(int(n)), time.time())  # the question goes beside it
            return f'Refused: "{label}" needs user approval and the security code first (send confirm).'
        if approved and not risky:
            return "Refused: approval applies only to the approved button."
        # Qt programs say yes to these calls and often do nothing: a real click there
        click = click or class_of(self.target).startswith("Qt") and self.mode != "background" or isinstance(c, drawn_text.Drawn)
        if not click:  # pressed without the mouse: his own stays where it is, Glide's shows what is pressed
            b = c.BoundingRectangle
            self.aim(b.xcenter(), b.ycenter())
        for get in () if click else ("GetInvokePattern", "GetTogglePattern", "GetSelectionItemPattern", "GetExpandCollapsePattern"):
            try:
                p = getattr(c, get)()
                if p is None:
                    continue
                if get == "GetInvokePattern":
                    p.Invoke(waitTime=0)
                    self.pressed = "quietly"
                elif get == "GetTogglePattern":
                    was = p.ToggleState
                    p.Toggle(waitTime=0)
                    back = lambda p=p, was=was: self._toggle_to(p, was)  # noqa: E731
                    self._can_undo(f'switched "{label[:40]}"', back, lambda p=p: (p.Toggle(waitTime=0), None)[1])
                elif get == "GetSelectionItemPattern":
                    p.Select(waitTime=0)
                else:
                    p.Expand(waitTime=0)
                return None
            except Exception:
                continue
        b = c.BoundingRectangle
        return self._click(b.xcenter(), b.ycenter(), how)

    def again(self, c: dict) -> bool:
        """A button that took the quiet press and did nothing gets one real click (not in browsers, whose pages may be slow,
        and never for something that needed a yes)."""
        if self.pressed != "quietly" or self.mode != "drive" or c.get("approved_order") or window_info(self.target)[0] in BROWSERS:
            return False
        self.pressed = ""
        try:
            b = self._node(c.get("n")).BoundingRectangle
            return self._click(b.xcenter(), b.ycenter()) is None
        except Exception:  # noqa: BLE001
            return False

    # --- text, values and undo ---

    def _can_undo(self, what: str, back=None, forth=None) -> None:
        self.edits.remember(screen_text.Change(what, self.target, back=back, forth=forth))

    @staticmethod
    def _show(windows: list, how: int) -> str | None:
        there = [w for w in windows if _u32.IsWindow(w)]
        for w in there:
            _u32.ShowWindow(w, how)
        if there and how != 6:
            force_front(there[0])
        return None if there else "that window is closed."

    @staticmethod
    def _toggle_to(p, state) -> str | None:
        for _ in range(3):
            if p.ToggleState == state:
                return None
            p.Toggle(waitTime=0)
            time.sleep(0.05)
        return None if p.ToggleState == state else "it didn't switch back."

    def _send(self, text: str) -> bool:
        """Send keystrokes until stopped or another window takes focus."""
        h = self.target or foreground()[0]
        self.front()
        if _u32.GetForegroundWindow() != h:
            return False
        exe = window_info(h)[0]
        return _type_unicode(text, lambda: self.stopped() or _u32.GetForegroundWindow() != h, soft=exe not in REAL_ENTER, burst=8,
                             real=exe in PLAIN_KEYS)

    def slower(self) -> bool:
        """The app mixed up fast typing: plain keys from now on. False when it already got them."""
        exe = window_info(self.target or foreground()[0])[0]
        if exe in PLAIN_KEYS:
            return False
        PLAIN_KEYS.add(exe)
        return True

    def type(self, n, text: str, how: str = "", old: str = "") -> str | None:
        """Text into a field. It is ADDED at the cursor unless the user asked to replace something; search and address boxes
        start fresh, like a person would. Without a number: where the cursor is."""
        exe = window_info(self.target or foreground()[0])[0]
        if refused := self._see_only():
            return refused
        if exe in UNLOCKABLE["terminal"]:  # no field in there, and Ctrl+A would land in front of the command as ^A
            return self.write(text)
        if refused := shell_refusal(self.target or foreground()[0], exe, text):
            return refused
        if exe in UNLOCKED:
            UNLOCK_USED[0] = time.time()
        if n:
            c, name = self._node(n), self.labels.get(int(n), "")
        else:
            self.front()
            c = self.edits.cursor_field()
            name = " ".join((c.Name or "").split()) if c is not None else eye.focused()
        if SECRET_FIELD.search(name) or (getattr(c, "IsPassword", False) if c is not None else eye.focused_secret()):
            return "Refused: Viola never types into password, OTP or PIN fields."
        if isinstance(c, drawn_text.Drawn):
            b = c.BoundingRectangle
            if refused := self._click(b.xcenter(), b.ycenter()):
                return refused
            return self._type_blind(None, text, how)
        if c is None or not screen_text.Field(c).ok or self._field_id(c) in self.mute:
            return self._type_blind(c, text, how or "insert")
        if n:
            b = c.BoundingRectangle
            self.aim(b.xcenter(), b.ycenter())
        if not how:
            how = "replace_all" if FRESH_BOX.search(name) else "insert"
        shown = self._field_looks(c) if text.strip() else None
        err = self.edits.edit(c, how, text, old)
        if err and err.startswith("CHANGED NOTHING") and shown is not None and not screen_text.Field(c).text().strip():
            from PIL import ImageChops

            now = self._field_looks(c)
            if now is not None and now.size == shown.size and sum(ImageChops.difference(shown, now).point(lambda v: 255 * (v > 40)).histogram()[128:]) >= max(60, 12 * min(len(text), 20)):
                self.mute.add(self._field_id(c))  # it says it is empty and the words are there to see: from now on by the keys alone
                self._can_undo("typed", lambda: self.key("ctrl+z"), lambda: self.key("ctrl+y"))
                return None
        return err

    def passage(self, n) -> str:
        """The whole text element n belongs to, exactly as the page has it: a line in the list is cut, and a word can stand apart."""
        c = self._node(n, True)
        best, up = " ".join((c.Name or "").split()), c
        for _ in range(2):  # words of their own colour are pieces of one paragraph
            up = up.GetParentControl()
            parts = up.GetChildren()[:400] if up is not None else []
            if not parts or any(x.ControlTypeName not in ("TextControl", "GroupControl", "HyperlinkControl") for x in parts):
                break
            joined = self._text_of(up) or " ".join(" ".join((x.Name or "").split()) for x in parts)
            if len(joined) > 1500 or "\n" in joined.strip():  # several paragraphs: too far up
                break
            best = joined if len(joined) > len(best) else best
        return " ".join(best.split())

    @staticmethod
    def _text_of(c) -> str:
        """An element's text through the document it is in, with the spaces between its pieces; "" when there is none."""
        doc = c
        try:
            while doc is not None and doc.ControlTypeName != "DocumentControl":
                doc = doc.GetParentControl()
            return doc.GetTextPattern().RangeFromChild(c).GetText(2000).strip() if doc is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    def type_at(self, n, text: str, wpm: float, fresh: bool = False) -> str | None:
        """Types at a chosen speed (words of five letters a minute) and waits up to 40 s for a field that isn't open yet.
        fresh: what an earlier try left in the field goes first."""
        if refused := self._see_only():
            return refused
        fields = [k for k, kind in self.kinds.items() if kind == "field"]
        n = n or (fields[0] if len(fields) == 1 else None)  # typed into the air otherwise, while the only field is still shut
        c = self._node(n, True) if n else None
        if c is None:
            self.front()
            c = self.edits.cursor_field()
        name = self.labels.get(int(n), "") if n else " ".join((getattr(c, "Name", "") or "").split())
        if SECRET_FIELD.search(name) or (getattr(c, "IsPassword", False) if c is not None else eye.focused_secret()):
            return "Refused: Viola never types into password, OTP or PIN fields."
        end = time.time() + 40
        while c is not None and not self._open_field(c):
            if self.stopped():
                return "Stopped typing: the user stopped it."
            if time.time() > end:
                return "that field didn't open for typing within 40 seconds."
            time.sleep(0.03)
        if c is not None and not self.edits.has_keyboard(c):
            b = c.BoundingRectangle
            if refused := self._click(b.xcenter(), b.ycenter()):
                return refused
        h = self.target or foreground()[0]
        self.front()
        if fresh and c is not None and screen_text.Field(c).ok and screen_text.Field(c).text().strip():
            self.auto.SendKeys("{Ctrl}a", waitTime=0.02)
        if not _type_unicode(text, lambda: self.stopped() or _u32.GetForegroundWindow() != h, gap=12.0 / min(max(wpm, 5.0), 1000.0),
                             real=True):
            return "Stopped typing: the window in front changed or the user stopped it."
        return None

    @staticmethod
    def _open_field(c) -> bool:
        """Can this field take text right now (a race or a form can keep it shut until a signal)?"""
        try:
            return bool(c.IsEnabled) and not getattr(c.GetValuePattern(), "IsReadOnly", False)
        except Exception:  # noqa: BLE001
            return bool(getattr(c, "IsEnabled", True))

    @staticmethod
    def _field_id(c) -> tuple:
        """One field of one window, also after the window was read again."""
        try:
            return tuple(c.GetRuntimeId())
        except Exception:  # noqa: BLE001
            return ()

    @staticmethod
    def _field_looks(c):
        """A field's pixels now, in grey; None when it can't be seen."""
        try:
            from PIL import ImageGrab

            b = c.BoundingRectangle
            return ImageGrab.grab(bbox=(b.left, b.top, b.right, b.bottom), all_screens=True).convert("L")
        except Exception:  # noqa: BLE001
            return None

    def _type_blind(self, c, text: str, how: str) -> str | None:
        """A field Windows can't read (drawn by the app itself: timelines, 3D and colour tools). Keystrokes only, and
        never "select all" unless the user requested the whole value to change."""
        if how in ("replace", "delete", "append"):
            return "Refused: that field can't be read, so a part of it can't be changed safely. Select the words first, or use key."
        if c is not None and not self.edits.has_keyboard(c):
            b = c.BoundingRectangle
            if refused := self._click(b.xcenter(), b.ycenter()):
                return refused
        self.front()
        if how == "replace_all":
            self.auto.SendKeys("{Ctrl}a", waitTime=0.04)
        code = c is not None and self._field_id(c) in self.mute  # an editor of its own: it indents new lines by itself
        for i, line in enumerate(text.split("\n") if code else [text]):
            if i:
                self.auto.SendKeys("{Shift}{Enter}", waitTime=0.02)
                self.auto.SendKeys("{Shift}{Home}", waitTime=0.02)  # what it put there goes when the line is typed
            if line and not self._send(line):
                return "Stopped typing: the window in front changed or the user stopped typing."
        self._can_undo("typed", lambda: self.key("ctrl+z"), lambda: self.key("ctrl+y"))
        return None

    def menu(self, path: str) -> str | None:
        """An entry of the program's menus in one go: "Color > Nodes > Add Serial Node"."""
        parts, before = [p.strip() for p in path.split(">") if p.strip()], set()
        for i, part in enumerate(parts[:5]):
            want, end, n = plain_name(part), time.time() + 1.5, None
            while n is None:
                self.plain = True
                try:
                    self.snapshot()
                finally:
                    self.plain = False
                kinds = ("menu", "item", "check") if i else ("menu",)  # an entry can carry a name the window has too: the new one
                here = [k for k, x in self.labels.items() if self.kinds[k] in kinds and k not in self.unnamed
                        and re.sub(r"[.…\s]+$", "", plain_name(x)) == re.sub(r"[.…\s]+$", "", want) and (part, self.rects[k]) not in before]
                n = here[0] if here else None
                if n is None and time.time() > end:
                    if i:
                        self.key("escape", i)
                    return f"there is no {part[:40]!r} in {' > '.join(parts[:i]) or 'the menu bar'}."
                if n is None:
                    time.sleep(0.05)
            before.add((part, self.rects[n]))
            if err := self.tap(n, False, click=self.qt_window()):
                self.key("escape", i + 1)
                return err
        return None

    def _named(self, name: str, kinds: tuple, wait: float = 0.0, plain: bool = True) -> int | None:
        """The number of the thing with exactly this name, looking again until `wait` seconds are over."""
        end = time.time() + wait
        while True:
            found = next((n for n, x in self.labels.items() if self.kinds[n] in kinds and plain_name(x) == plain_name(name)), None)
            if found or time.time() >= end or self.stopped():
                return found
            self.plain = plain
            try:
                self.snapshot()
            finally:
                self.plain = False

    _met: set[int] = set()  # the Blender windows that already took a script

    def blender(self, code: str) -> str | None:
        """A script for the scene in Blender, through the Python console: the 3D view becomes it for a moment."""
        h = self.target or foreground()[0]
        if window_info(h)[0] != "blender.exe":
            return "Refused: scripts run in Blender only."

        typed = []

        def type_line(line: str) -> str | None:
            typed.append(line)
            self.front()
            b = wintypes.RECT()
            _u32.GetWindowRect(h, ctypes.byref(b))
            x, y = int(b.left + (b.right - b.left) * .36), int(b.top + (b.bottom - b.top) * .45)
            _u32.SetCursorPos(x - 3, y)
            time.sleep(0.05)
            _u32.mouse_event(1, 3, 0, 0, 0)  # Blender's keys go to the part of the window under the mouse
            time.sleep(0.08)
            if h not in self._met or len(typed) > 1:  # Blender's welcome picture, a menu or a question would take the keys. Not every time: Esc also stops a film that plays
                self.auto.SendKeys("{Esc}", waitTime=0.12)
                self.auto.SendKeys("{Esc}", waitTime=0.12)
                self._met.add(h)
            self.auto.SendKeys("{Shift}{F4}", waitTime=0.25)
            self.auto.SendKeys("{Shift}{Enter}", waitTime=0.08)  # the console's own "clear line"
            if not _type_unicode(line, lambda: self.stopped() or _u32.GetForegroundWindow() != h, real=True):
                return "Stopped typing: the window in front changed or the user stopped it."
            self.auto.SendKeys("{Enter}", waitTime=0.05)
            return None

        err, self.done_there = blender_work.run(code, type_line, self.stopped, window=h)
        if typed and _u32.GetForegroundWindow() == h:  # the 3D view again
            self.auto.SendKeys("{Shift}{F5}", waitTime=0.2)
        if not err and code not in ("undo", "redo"):
            self._can_undo("the scene", lambda: self.blender("undo"), lambda: self.blender("redo"))
        return err

    def effect(self, name: str) -> str | None:
        """DaVinci Resolve, Color page: an effect of its library on a new node of its own, found by name and checked."""
        from PIL import ImageGrab

        self.snapshot()
        nodes = self._named("Nodes", ("check",))
        if window_info(self.target)[0] != "resolve.exe" or not nodes or not self.video:
            return "Refused: effect works on DaVinci Resolve's Color page only; open it first (shift+6)."
        if not self._named("Library", ("check", "tab", "button")) and (err := self._tap(self._named("Effects", ("check",)), False)):
            return err
        library = self._named("Library", ("check", "tab", "button"), 2.0)
        if not library:
            return "FAILED: the effects list didn't open."
        self._tap(library, False)
        left = self.rects[library][0] - 30

        def box() -> int | None:
            return next((n for n, k in self.kinds.items() if k == "field" and self.rects[n][0] > left), None)
        if not box():
            if opener := next((n for n, x in self.labels.items() if "Toggle Search Bar" in x and self.rects[n][0] > left), None):
                self._tap(opener, False)
            end = time.time() + 1.2
            while not box() and time.time() < end:
                self.snapshot()
        field = box()
        if not field:
            return "FAILED: the effects list has no search box."
        under = self.rects[field][3]
        if err := self.type(field, name, "replace_all"):
            return err
        row, end = None, time.time() + 2.0
        while not row and time.time() < end:
            time.sleep(0.15)
            self.snapshot()
            hits = [n for n, x in self.labels.items() if self.rects[n][1] > under and self.rects[n][0] > left and self.kinds[n] in ("drawn", "text", "item")
                    and re.match(re.escape(plain_name(name)) + r"\b", plain_name(x))]
            row = min(hits, key=lambda n: self.rects[n][1], default=None)
        if not row:
            return f"FAILED: there is no effect called {name[:40]!r} in the list."
        a = self.rects[row]
        if err := self.key("alt+s"):  # a node of its own
            return err
        graph, end, node = (self.video[0][2] + 4, 105, left, self.video[0][3] + 40), time.time() + 1.5, None
        before = number_box.outlined(ImageGrab.grab(bbox=graph, all_screens=True))
        while time.time() < end:
            time.sleep(0.12)
            node = number_box.outlined(ImageGrab.grab(bbox=graph, all_screens=True))
            if node and node != before:
                break
        if not node:
            return "FAILED: the new node isn't in sight."
        self._carry((a[0] + a[2]) // 2, (a[1] + a[3]) // 2, graph[0] + node[0], graph[1] + node[1])
        if self._named(name, ("text",), 2.0) is None:  # its settings open when it is really on the node
            self.key("ctrl+z")
            return f"FAILED: {name[:40]} didn't stay on the node."
        self._can_undo(f"added {name[:40]}", lambda: self.key("ctrl+z", 2), lambda: self.key("ctrl+y", 2))
        return None

    def _clips(self) -> tuple[dict, int, int]:
        """The clips of Resolve's Color page: ({number: x of its middle}, y of the row, the number that is open now or 0)."""
        from PIL import ImageGrab

        self.plain = True
        try:
            self.snapshot()
        finally:
            self.plain = False
        if not self.strip or window_info(self.target)[0] != "resolve.exe":
            return {}, 0, 0
        left, top, right, bottom = (max(0, v) for v in self.strip)
        img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
        # the number stands over the left corner of its picture; the picture is about 90 wide for every 50 of height
        clips = {n: left + x + (bottom - top) // 3 for n, x in drawn_text.clip_numbers(img.crop((0, 4, img.width, 28))).items()}
        now = number_box.outlined(img)
        open_now = min(clips, key=lambda n: abs(clips[n] - left - now[0]), default=0) if now else 0
        return clips, top + (bottom - top) // 2, open_now

    def clip(self, number: int) -> str | None:
        """Open a clip of the Color page by its number (-1: the last one)."""
        clips, y, _now = self._clips()
        end = time.time() + 3.0
        while number not in clips and time.time() < end and not self.stopped():  # the Color page may only just be opening
            time.sleep(0.15)
            clips, y, _now = self._clips()
            if number == -1 and clips:
                break
        number = max(clips, default=0) if number == -1 else number
        if number not in clips:
            return f"Refused: there is no clip {number} in the row (there: {', '.join(map(str, clips)) or 'none'})."
        return self._click(clips[number], y)

    def _which(self, what: str, row, middles: dict) -> list[int]:
        """The clips meant by "all", "a-roll" (someone's face is in the picture) or "b-roll" (the others); never a title."""
        from PIL import Image

        high, out = row.height, []
        for n, x in middles.items():
            half = round(high * 0.45)
            under = row.crop((max(0, x - half), round(high * 0.77), x + half // 2, round(high * 0.89))).convert("L")
            if under.getextrema()[1] < 120:  # a title has no file, so no format is written under it
                continue
            if what.startswith(("a", "b")) and what != "all":
                small = row.crop((max(0, x - half), round(high * 0.21), x + half, round(high * 0.73)))
                if (drawn_text.face(small.resize((small.width * 3, small.height * 3), Image.BICUBIC)) is not None) != what.startswith("a"):
                    continue
            out.append(n)
        return out

    def copy_grade(self, source, targets) -> str | None:
        """Everything done to the light and colour of one clip, put on others: Resolve's own way (select them, middle-click it)."""
        from PIL import ImageGrab

        clips, y, now = self._clips()
        if not clips:
            return "Refused: this works on DaVinci Resolve's Color page only; open it first (shift+6)."
        source = int(source or now)
        left, top = max(0, self.strip[0]), max(0, self.strip[1])
        third = (self.strip[3] - top) // 3
        row = ImageGrab.grab(bbox=(left, top, self.strip[2], self.strip[3]), all_screens=True).convert("RGB")
        if isinstance(targets, str) and not re.fullmatch(r"[\d, ]+", targets) or not targets:
            wanted = [n for n in self._which(str(targets or "all").lower(), row, {n: x - left for n, x in clips.items()}) if n != source]
        else:
            wanted = [int(n) for n in (re.findall(r"\d+", targets) if isinstance(targets, str) else targets if isinstance(targets, list) else [targets])]
        if source not in clips or not wanted or any(n not in clips or n == source for n in wanted):
            return f"Refused: the clips in the row are {', '.join(map(str, clips))}, the one to copy from is {source}."
        def graded(n: int) -> bool:  # a graded clip has a coloured frame round its number
            x = clips[n] - third
            return number_box.colourful(ImageGrab.grab(bbox=(max(0, x - 18), top + 2, x + 18, top + 28), all_screens=True))

        # One by one, never as a group: a group's old looks are gone for good, while each clip keeps its own undo
        done, bare = [], []
        for n in wanted:
            if self.stopped():
                break
            if err := self._click(clips[n], y):
                return err
            time.sleep(0.35)
            self.auto.MiddleClick(clips[source], y, waitTime=0.05)
            end = time.time() + 1.2
            while not (there := graded(n)) and time.time() < end:
                time.sleep(0.06)
            (done if there else bare).append(n)
        time.sleep(0.15)
        self._click(clips[source], y)
        self._can_undo(f"copied the look of clip {source} to clip {', '.join(map(str, done))}",
                       lambda: self._on_clips(done, "ctrl+z"), lambda: self._on_clips(done, "ctrl+shift+z"))
        return f"FAILED for clip {', '.join(map(str, bare))}: no grade shows there." if bare else None

    def _on_clips(self, numbers: list, keys: str) -> str | None:
        """The same shortcut on several clips of the Color page, then back to the one that was open."""
        clips, y, now = self._clips()
        if any(n not in clips for n in numbers):
            return "Refused: the clips aren't in the row any more; open the Color page first."
        for n in [*numbers, *([now] if now else [])]:
            if err := self._click(clips[n], y):
                return err
            time.sleep(0.4)
            if n in numbers and (err := self.key(keys)):
                return err
            time.sleep(0.15)
        return None

    def _carry(self, x: int, y: int, x2: int, y2: int) -> None:
        """Drag something onto something else at a hand's pace: programs notice a drag only when it moves in steps."""
        self.aim(x, y)
        _u32.SetCursorPos(x, y)
        time.sleep(0.04)
        _u32.mouse_event(0x0002, 0, 0, 0, 0)
        try:
            time.sleep(0.08)
            for i in range(1, 21):
                _u32.SetCursorPos(x + (x2 - x) * i // 20, y + (y2 - y) * i // 20)
                _u32.mouse_event(0x0001, 0, 0, 0, 0)
                time.sleep(0.015)
            time.sleep(0.12)
        finally:
            _u32.mouse_event(0x0004, 0, 0, 0, 0)
            self.aim(x2, y2, press=False)

    def _box(self, name: str) -> int | None:
        """The number of the box called this, also when its panel is only just opening."""
        want, end = plain_name(name), time.time() + 1.6
        panel, looked = number_box.panel_of(window_info(self.target)[0], want), 0
        while True:
            for n, label in self.labels.items():
                if self.kinds.get(n) in FITS["set"] and plain_name(label) == want:
                    try:
                        self._node(n)
                        return n
                    except ValueError:
                        continue  # greyed out, or from a panel that has closed since
            if time.time() > end or self.stopped():
                return None
            looked += 1
            if panel and looked == 2:  # not there on a fresh look: open the panel it lives in
                button = next((n for n, x in self.labels.items() if x == panel), None)
                if button and self._tap(button, False) is None:
                    end = time.time() + 1.6
                    time.sleep(0.1)
            self.plain = True  # names are enough here: no reading of painted text
            try:
                self.snapshot()
            finally:
                self.plain = False

    def _viewer(self, rect: tuple | None) -> tuple | None:
        """An editor's video picture as it looks now: (the viewer's place, its pixels), before any mask is drawn over it."""
        if not rect or _covered(self.target):
            return None
        try:
            from PIL import ImageGrab

            box = tuple(max(0, v) for v in rect)
            return box, ImageGrab.grab(bbox=box, all_screens=True)
        except Exception:  # noqa: BLE001
            return None

    def _on_video(self, c: dict) -> dict | str:
        """c["at"] on the video in an editor -> the boxes that put a mask there: "face", "face left", "face right" or a point [x, y]."""
        frame, exe = self.ring.get(c.get("fid")) or self.ring.newest(), window_info(self.target)[0]
        if not self.video or exe not in number_box.PLACE:
            return "Refused: at works only on the video picture of an editor; set its boxes instead."
        box, img = self.video
        video = number_box.video_part(img, box)
        if isinstance(c["at"], str):
            part = img.crop(tuple(round(v - box[i % 2]) for i, v in enumerate(video)))
            if (found := self._face_in(video, part)) is None:
                return "Refused: no face found in the video picture; give at as the point [x, y] where it is."
            side = re.search(r"left|right", c["at"].lower())
            return number_box.on_face(exe, video, tuple(v + video[i % 2] for i, v in enumerate(found)), side[0] if side else "")
        try:
            x, y = frame.to_desktop(*(float(v) for v in c["at"][:2]))
        except (AttributeError, TypeError, ValueError):
            return "Refused: at needs a point [x, y] of the picture."
        if not (video[0] <= x <= video[2] and video[1] <= y <= video[3]):
            return "Refused: that point isn't on the video picture. Look again where it is."
        return number_box.place(exe, video, x, y)

    def _face_in(self, video: tuple, part) -> tuple | None:
        """The face in the video picture. The circles of masks made since then are drawn over it: the face is where it was."""
        found = self.face_seen[1] if self.face_seen and self.face_seen[0] == video else drawn_text.face(part)
        self.face_seen = (video, found) if found else None
        return found

    def _skin(self) -> dict:
        """How bright the face in the video picture is now, in percent, once the picture has settled: {"": all of it, "left": .., "right": ..}."""
        from PIL import ImageChops

        last = None
        for _ in range(12):
            box, img = self._viewer(self.video[0]) or self.video
            small = img.convert("L").resize((96, 54))
            if last is not None and max(ImageChops.difference(small, last).getextrema()) <= 3:
                break
            last = small
            time.sleep(0.12)
        video = number_box.video_part(self.video[1], box)
        part = img.crop(tuple(round(v - box[i % 2]) for i, v in enumerate(video)))
        face = self._face_in(video, part)
        return number_box.skin(part, face) if face else {}

    def expose(self, values: dict, want, at: str = "") -> str | None:
        """Boxes like set_many, and then the node's Gain until the face (or its left or right side) is `want` percent bright."""
        try:
            want = min(85.0, max(4.0, float(want)))
        except (TypeError, ValueError):
            return "Refused: light is the brightness wanted, in percent."
        if not self.video or window_info(self.target)[0] not in number_box.PLACE:
            return "Refused: light works only on the video picture of an editor; set its boxes instead."
        side, start = (re.search(r"left|right", at.lower()) or [""])[0], len(self.edits.done)
        for _ in range(4 if side else 1):  # the base may have been set just now: the picture follows a moment later
            black, white = number_box.tones(*(self._viewer(self.video[0]) or self.video)[::-1])
            if black <= number_box.FLAT or self.stopped():
                break
            time.sleep(0.25)
        if side and black > number_box.FLAT:
            return (f"Refused: still flat log footage (black at {black:.0f}%): light on it looks like fog. Take the new node back (undo), then the base on "
                    "the first node, without at: Contrast, Pivot, Saturation, light; then alt+c and this again.")
        values = {k: v for k, v in values.items() if k != "Gain Y"}
        if values and (err := self.set_many(values)):
            return err
        if not (now := self._skin()):
            return "Refused: no face found in the video picture to measure; set Gain Y instead."
        gain = 1.0
        for _ in range(3):
            if abs(now[side] - want) <= 2.5 or self.stopped():
                break
            gain, was = min(1.7 if side else 2.4, max(0.3, gain * want / max(1.0, now[side]))), gain  # more from one side is a spotlight
            if abs(gain - was) < 0.01:
                break
            if err := self.set_many({"Gain Y": round(gain, 2)}):
                return err
            now = self._skin() or now
        if not side and not at:  # the base: a finished picture has a real black, or everything after it looks milky
            lift = 0.0
            for _ in range(3):
                black_now = number_box.tones(*(self._viewer(self.video[0]) or self.video)[::-1])[0]
                if black_now <= 7 or self.stopped():
                    break
                lift = max(-0.12, lift - (black_now - 4.5) / 100)
                if self.set_many({"Lift Y": round(lift, 2)}):
                    break
                now = self._skin() or now
        self._as_one(start, "the light")
        self.lit = f"measured: face left {now['left']:.0f}%, right {now['right']:.0f}%"
        after = number_box.tones(*(self._viewer(self.video[0]) or self.video)[::-1])
        self.lit += f", black {after[0]:.0f}%, brightest {after[1]:.0f}% (was {white:.0f}%)"
        if after[1] > 88 and after[1] - white > 12:
            self.lit += ": TOO STRONG, it burns"
        return None

    def _as_one(self, start: int, what: str) -> None:
        """All edits since `start` are taken back together."""
        one = self.edits.done[start:]
        if len(one) < 2 or not all(x.back for x in one):
            return
        del self.edits.done[start:]

        def way(steps: list, attr: str, keys: str) -> str | None:
            errs = [e for x in steps if (e := getattr(x, attr)())]
            return self.key(keys, len(steps)) if len(errs) == len(steps) else "; ".join(errs) or None  # its panel is closed: the app's own
        self._can_undo("set " + what[:80], lambda: way(one[::-1], "back", "ctrl+z"), lambda: way(one, "forth", "ctrl+y"))

    def set_many(self, values: dict) -> str | None:
        """Several boxes by name in one go ({"Pan": 55, "Soft 1": 8}); undone together."""
        if refused := self._see_only():
            return refused
        start, wrong, done = len(self.edits.done), [], []
        for name, value in list(values.items())[:16]:
            if self.stopped():
                return "Stopped."
            n = self._box(str(name))
            err = f"there is no box called {str(name)[:40]}" if n is None else self.set_value(n, str(value))
            if err:
                wrong.append(err)
            else:
                done.append(str(name)[:30])
        self._as_one(start, ", ".join(done))
        return (f"set {', '.join(done)}, but " if done and wrong else "") + "; ".join(wrong)[:300] if wrong else None

    def set_value(self, n, value: str) -> str | None:
        """An exact value in a slider, number box or drop-down, read back afterwards."""
        c, name = self._node(n), self.labels.get(int(n), "")
        if refused := self._see_only():
            return refused
        if isinstance(c, number_box.NumberBox):
            was = c.value()
            if (err := c.put(self, value)) is None and was is not None:
                self._can_undo(f"set {name[:40]}", lambda: c.put(self, f"{was:g}"), lambda: c.put(self, value))
            return err
        num = re.search(r"-?\d+(?:[.,]\d+)?", str(value))
        try:
            p = c.GetRangeValuePattern()
        except Exception:  # noqa: BLE001
            p = None
        if p and num:
            v, was = float(num[0].replace(",", ".")), p.Value
            if not p.Minimum <= v <= p.Maximum:
                return f"Refused: {name[:40] or 'that'} goes from {p.Minimum:g} to {p.Maximum:g}."
            if not p.IsReadOnly:
                p.SetValue(v, waitTime=0)
                time.sleep(0.05)
                if abs(p.Value - v) <= max(abs(p.SmallChange or 0), abs(v) * 0.01, 1e-6):
                    self._can_undo(f"set {name[:40]}", lambda: (p.SetValue(was, waitTime=0), None)[1], lambda: (p.SetValue(v, waitTime=0), None)[1])
                    return None
                p.SetValue(was, waitTime=0)
        if err := self.type(n, str(value), "replace_all"):
            return err
        self.auto.SendKeys("{Enter}" if window_info(self.target)[0] not in BROWSERS else "{Tab}", waitTime=0.04)
        return None

    def undo(self, back: bool) -> str:
        """Undo the last change exactly, falling back to the app's own undo."""
        e = self.edits
        if (e.done if back else e.undone):
            last = (e.done if back else e.undone)[-1]
            if last.control is None and last.back is None:
                exe = window_info(self.target or foreground()[0])[0]
                if exe in BROWSERS or exe in DELETES_THINGS:  # there Ctrl+Z means something else, or nothing
                    return f"NOT EXACT: the last thing was: {last.what}"
                (e.done if back else e.undone).pop()  # use the native undo shortcut
                if err := self.key("ctrl+z" if back else "ctrl+y"):
                    return err
                (e.undone if back else e.done).append(last)
                return f"{'undo' if back else 'redo'}: {last.what}"
            if last.hwnd and last.hwnd != self.target and _u32.IsWindow(last.hwnd) and not verdict(*window_info(last.hwnd)):
                self.target = last.hwnd
            return e.step(back)
        keys = "ctrl+z" if back else "ctrl+y"
        if err := self.key(keys):
            return err
        e.undone.append(screen_text.Change("the last step in the app", self.target, back=lambda: self.key("ctrl+z"),
                                           forth=lambda: self.key("ctrl+y"))) if back else None
        return f"{'undo' if back else 'redo'}: the app's own ({keys})"

    def write(self, text: str) -> str | None:
        """Type text as keystrokes into the target window (terminals, Claude Code, editors have no field to
        set): only in an app the user unlocked with the code."""
        h = self.target or foreground()[0]
        exe, title = window_info(h)
        if exe not in UNLOCKED:
            return f"Refused: write is only for an app the user unlocked (send unlock first); {app_name(h)} isn't."
        if refused := self._see_only():
            return refused
        if SECRET_FIELD.search(title or ""):
            return "Refused: Viola never types into password, OTP or PIN prompts."
        self.front()
        time.sleep(0.15)
        if _u32.GetForegroundWindow() != h:
            return f"Refused: couldn't bring {app_name(h)} to the front to type."
        if refused := shell_refusal(h, exe, text):
            return refused
        UNLOCK_USED[0] = time.time()
        return None if _type_unicode(text, lambda: self.stopped() or _u32.GetForegroundWindow() != h) else \
            "Stopped typing: the window in front changed or the user stopped typing."

    def _see_only(self) -> str | None:
        """Off-limits windows (Claude, terminals, editors...) are see-only: no keys or wheel into them."""
        h = self.target or foreground()[0]
        why = verdict(*window_info(h))
        if why and stay.where("laptop") and stay.outside("laptop", *window_info(h)):
            return f"Refused: {stay.why('laptop')}."
        return f"Refused: {app_name(h)} is see-only for Viola." if why else None

    def _chord(self, seq: str) -> None:
        """A shortcut with Alt, as a keyboard sends it. SendKeys presses the right Alt, which is Ctrl+Alt on many layouts."""
        *mods, last = re.findall(r"\{\w+\}|.", seq)
        codes = [{"{Ctrl}": 0xA2, "{Shift}": 0xA0, "{Alt}": 0xA4}[m] for m in mods]
        vk = self.auto.SpecialKeyNames.get(last[1:-1].upper(), 0) if len(last) > 1 else _u32.VkKeyScanW(ctypes.c_wchar(last)) & 0xFF
        codes.append(vk)
        far = 1 if vk in range(0x21, 0x2F) else 0  # arrows, home, delete: the grey keys
        for c in codes:
            _u32.keybd_event(c, _u32.MapVirtualKeyW(c, 0), far if c == vk else 0, 0)
            time.sleep(0.015)
        for c in reversed(codes):
            _u32.keybd_event(c, _u32.MapVirtualKeyW(c, 0), 2 | (far if c == vk else 0), 0)
        time.sleep(0.02)

    def key(self, keys: str, times: int = 1) -> str | None:
        """One shortcut, or the same key a few times. Which ones are allowed: key_sequence()."""
        seq = key_sequence(keys)
        if seq.startswith("Refused"):
            return seq
        if refused := self._see_only():
            return refused
        self.front()
        if self.target and _u32.GetForegroundWindow() != self.target:
            return f"Refused: couldn't bring {app_name(self.target)} to the front for the keys."
        exe, low = window_info(self.target)[0], seq.lower()
        if exe in SHELLS and low in ("{ctrl}v", "{ctrl}{shift}v", "{shift}{insert}"):
            if refused := shell_refusal(self.target, exe, self.auto.GetClipboardText() or ""):
                return refused
        elif exe in SHELLS and re.search(r"\{enter\}|\{esc\}|\{ctrl\}[cu]$", low):
            shell_done(self.target)
        if not re.fullmatch(r"\{(?:alt|ctrl)\}[csdz]", low):
            self.face_seen = None
        if self.final and re.fullmatch(r"\{enter\}|\{space\}| |y", low) and self.edits.cursor_field() is None and len(self.labels) < 25:
            return "Refused: this box warns that it can't be undone. Use confirm on its button instead."
        if "{enter}" in low and exe not in UNLOCKED:
            try:  # Enter in a chat box needs the same approval as Send
                box = eye.focused()
            except Exception:  # noqa: BLE001
                box = ""
            if MESSAGE_BOX.search(box) or (low != "{enter}" and exe in BROWSERS):  # Ctrl+Enter sends a mail
                return f'Refused: Enter in "{box[:40]}" would send it. Use confirm on its Send button instead.'
        field = self.edits.cursor_field()
        if field is None:
            if "{delete}" in low and (exe in BROWSERS or exe in DELETES_THINGS):
                return "Refused: Delete here removes more than text. Use confirm on the app's own Delete button."
            if exe in BROWSERS and re.fullmatch(r"[^{}]|\{shift\}.", low):
                return "Refused: single letters are shortcuts on some sites (delete, send). Use the page's own button."
        if getattr(field, "IsPassword", False) or eye.focused_secret():
            return "Refused: Viola never types into password, OTP or PIN fields."

        def press() -> None:
            for _ in range(max(1, min(int(times or 1), 30))):
                if self.stopped():
                    return
                if "{Alt}" in seq:
                    self._chord(seq)
                else:
                    self.auto.SendKeys(seq, waitTime=0.02)
        if re.search(r"\{(back|delete)\}|\{ctrl\}[xvk]", low):
            return self.edits.around(press)
        press()
        if low not in MOVES and not re.search(r"\{ctrl\}(\{shift\})?[zyc]$", low):
            self._can_undo(f"pressed {keys}")  # no exact way back: the model decides how to reverse it
        return None

    def scroll(self, direction: str, amount: str = "", n=None) -> str | None:
        """In the list or panel where element n is, else in the middle of the window. Gentle: one wheel notch at a time with a pause ("little" 2 notches, normal 4, "page" 8)."""
        if refused := self._see_only():
            return refused
        self.front()
        hwnd = self.target or foreground()[0]
        r = wintypes.RECT()
        _u32.GetWindowRect(hwnd, ctypes.byref(r))
        x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        if n:
            b = self._node(n).BoundingRectangle
            x, y = b.xcenter(), b.ycenter()
        self.auto.SetCursorPos(x, y)
        wheel = self.auto.WheelUp if direction == "up" else self.auto.WheelDown
        for _ in range({"little": 2, "page": 8}.get(amount, 4)):
            wheel(wheelTimes=1, interval=0.0, waitTime=0.0)
            time.sleep(0.09)
        return None

    def drag(self, n, to) -> str | None:
        """Press on element n, move slowly to element to, release (sliders, reordering, moving items)."""
        a, b = self._node(n), self._node(to)
        exe, _title = window_info(self.target)
        if exe == "explorer.exe":
            return "Refused: dragging in File Explorer moves files; move them manually."
        ra, rb = a.BoundingRectangle, b.BoundingRectangle
        self.front()
        self.auto.DragDrop(ra.xcenter(), ra.ycenter(), rb.xcenter(), rb.ycenter(), moveSpeed=1.5, waitTime=0.1)
        self._can_undo(f"dragged {self.labels.get(int(n), '')[:40]}")
        return None


def open_target(url: str = "", path: str = "") -> str | None:
    if stay.where("laptop") and not (url and BROWSERS & stay.programs("laptop")):
        return f"Refused: {stay.why('laptop')}."
    if url:
        url, wrong = links.checked(url)
        if wrong:
            return wrong
        webbrowser.open(url)
        return None
    p = Path(os.path.expandvars(os.path.expanduser(path or "")))
    if not p.exists():
        return f"Not found: {p}"
    if p.is_file() and p.suffix.lower() in NOT_OPENED:
        return "Refused: Viola never starts programs or scripts."
    os.startfile(str(p))  # noqa: S606 (requested folder or document)
    return None


def current_location() -> dict:
    """The folder open in the Explorer window in front (or the last active one), or the browser's page."""
    hwnd, exe, title = LAST_SEEN.get("hwnd", 0), LAST_SEEN.get("exe", ""), LAST_SEEN.get("title", "")
    fh, fexe, ftitle = foreground()
    if not verdict(fexe, ftitle) and fexe != "pythonw.exe":
        hwnd, exe, title = fh, fexe, ftitle
    if not hwnd:
        return {"error": "No window seen yet."}
    if verdict(exe, title):
        return {"error": "That window is private or off-limits."}
    import comtypes.client

    if exe == "explorer.exe":
        try:
            for w in comtypes.client.CreateObject("Shell.Application").Windows():
                if int(w.HWND) == int(hwnd):
                    return {"path": str(w.Document.Folder.Self.Path), "title": title}
        except Exception as e:
            return {"error": f"Couldn't read the folder: {e}"}
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        top = auto.ControlFromHandle(hwnd)
        for c, _d in auto.WalkControl(top, maxDepth=12):
            if c.ControlTypeName == "EditControl" and re.search(r"address|search bar|url", c.Name or "", re.I):
                try:
                    url = c.GetValuePattern().Value
                    if url:
                        return {"url": url if "://" in url else "https://" + url, "title": title}
                except Exception:
                    break
    return {"error": f"Couldn't find a folder or page in {exe}."}


# Remember the last permitted foreground window to resolve "this folder" after a voice command.
LAST_SEEN: dict = {}


def _watch_foreground() -> None:
    while True:
        try:
            hwnd, exe, title = foreground()
            if exe and exe not in ("pythonw.exe", "python.exe") and not verdict(exe, title):
                LAST_SEEN.update(hwnd=hwnd, exe=exe, title=title, at=time.time())
        except Exception:
            pass
        time.sleep(2)


threading.Thread(target=_watch_foreground, name="viola-foreground", daemon=True).start()


# --- The indicator ---------------------------------------------------------------------------------------

def Indicator(on_stop):
    """The takeover bar. The new live drawer with Vee (viola.exe overlay: glass bar, action chips, Stop pill, task
    drawer) when Viola's Windows engine is installed; otherwise the Tk bar below. VIOLA_TK_BAR=1 forces Tk."""
    exe = os.getenv("VIOLA_ENGINE", "")
    if exe and Path(exe).is_file() and os.getenv("VIOLA_TK_BAR") != "1":
        for what in ("core", "overlay"):  # "core": the bar with the native eyes and input hooks; older engines: bar only
            try:
                bar = _EngineIndicator(exe, on_stop, what)
            except OSError as e:
                _log(f"engine bar unavailable ({type(e).__name__}); using the Tk bar")
                break
            if what == "overlay" or bar.ready.wait(3) and bar.proc.poll() is None:
                return bar
            bar.close()
    if sync_paths.local():
        raise RuntimeError("Viola's bar couldn't start. Install Viola again.")
    return _TkIndicator(on_stop)


def prepare() -> None:
    """Load what the first Glide needs while nobody waits: the readers, the picture code and the list of apps."""
    import comtypes.client  # noqa: F401
    import uiautomation as auto

    from PIL import Image, ImageDraw, ImageFont, ImageGrab  # noqa: F401
    with auto.UIAutomationInitializerInThread():
        try:
            eye._uia()
        except Exception as e:  # noqa: BLE001
            _log(f"prepare: {type(e).__name__}")
    installed_apps.refresh()
    drawn_text.warm()  # starts the text readers


class _EngineIndicator:
    """Drive `viola.exe core` over JSON lines. Stop and bar touches are distinct from {"event":"him"}
    for user clicks and typing. Windows marks automated input separately. Replies carry the request id."""

    def __init__(self, exe: str, on_stop, what: str = "core") -> None:
        import subprocess

        self.on_stop, self.touched, self.closed = on_stop, 0.0, False
        self.ready, self.hooks = threading.Event(), False
        self.on_him = self.on_esc = self.on_typed = self.on_answer = self.on_mic = lambda *a: None
        self.waiting: dict[int, tuple[threading.Event, dict]] = {}
        self.asked = 0
        self.lock = threading.Lock()
        env = dict(os.environ, VIOLA_MANAGED="1")  # "Open in Viola app" opens the connected Viola window
        self.proc = subprocess.Popen([exe, *what.split()], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding="utf-8", cwd=str(Path(exe).parent),
                                     env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _BAR_PIDS.add(self.proc.pid)
        threading.Thread(target=self._read, name="viola-bar", daemon=True).start()

    def _read(self) -> None:
        import json

        for line in self.proc.stdout:
            word = line.strip()
            if word == "touch":
                self.touched = time.time()
            elif word == "stop" and not self.closed:
                self.touched = time.time()
                threading.Thread(target=self.on_stop, daemon=True).start()
            elif word.startswith("{"):
                m = json.loads(word)
                kind = m.get("event")
                if kind == "ready":
                    self.hooks = bool(m.get("hooks"))
                    self.ready.set()
                elif kind == "him":
                    self.on_him(m.get("what") or "")
                elif kind == "esc":
                    self.on_esc()
                elif kind == "typed":  # Enter in the bar's input box
                    threading.Thread(target=self.on_typed, args=(m.get("text") or "",), daemon=True).start()
                elif kind == "mic":  # the microphone in the input box: start, stop or cancel
                    self.on_mic(str(m.get("do") or ""))
                elif kind == "answer":  # the user pressed an answer button in the bubble
                    threading.Thread(target=self.on_answer, args=(str(m.get("id") or ""), int(m.get("i") or 0),
                                                                  str(m.get("text") or "")), daemon=True).start()
                elif m.get("id") in self.waiting:
                    ev, box = self.waiting[m["id"]]
                    box.update(m)
                    ev.set()
        self.ready.set()
        for ev, _box in list(self.waiting.values()):  # it is gone: nobody waits for an answer
            ev.set()

    def ask(self, op: str, timeout: float = 4.0, **args) -> dict | None:
        """One question to the native eyes; None when there is no answer (then Python does it)."""
        if self.closed or self.proc.poll() is not None:
            return None
        with self.lock:
            self.asked += 1
            n = self.asked
        ev, box = threading.Event(), {}
        self.waiting[n] = (ev, box)
        try:
            self._send({"id": n, "op": op, **args})
            if not ev.wait(timeout) or not box or box.get("error"):
                if box.get("error"):
                    _log(f"core: {op}: {box['error'][:90]}")
                return None
            return box
        finally:
            self.waiting.pop(n, None)

    def _send(self, msg: dict) -> None:
        import json

        with self.lock:
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                pass

    def say(self, text: str) -> None:
        self._send({"type": "say", "text": (text or "")[:200]})

    def rest(self, listening: bool) -> None:
        """Live with no task: "Listening" on a call, else "Ready", and under it "Screen shared"."""
        self._send({"type": "rest", "listening": listening})

    def board(self, data: dict) -> None:
        cur = data.get("current") or {}
        tasks = []
        for t in [t for t in data.get("tasks") or [] if t.get("label") != "Waiting for you"][:6]:
            st, started = t.get("state", "queued"), t.get("started") or 0
            tasks.append({"label": t.get("label") or " ".join((t.get("goal") or "").split()[:4]), "state": st,
                          "age": (time.time() - started) if st == "running" and started else -1,
                          "urgent": t.get("priority") == "urgent"})
        self._send({"type": "board", "goal": cur.get("label") or cur.get("goal") or "",
                    "steps": [str(s) for s in (cur.get("steps") or [])][-6:], "waiting": cur.get("waiting") or "",
                    "tasks": tasks})

    def point(self, x: int, y: int) -> None:
        self._send({"type": "point", "x": int(x), "y": int(y)})

    def mark(self, rect, text: str = "") -> None:
        """A box round this place of the screen with a few words, until the user clicks; None takes it away."""
        self._send({"type": "guide", "rect": [int(v) for v in rect] if rect else None, "text": text[:80]})

    def aim(self, x: int, y: int, press: bool = True) -> None:
        """Glide's own cursor goes along with what it does, without making it wait; press: a ripple there."""
        self._send({"type": "point", "x": int(x), "y": int(y), "go": True})
        if press:
            self._send({"type": "tap"})

    def title(self, text: str) -> None:
        """The task's short title in the bar's chip ("" goes back to the board's goal)."""
        self._send({"type": "title", "text": (text or "")[:120]})

    def chip(self, kind: str = "", text: str = "") -> None:
        """The second chip under the status: "slow" (a page or the line is slow), "check" (a step is checked); "" clears."""
        self._send({"type": "chip", "kind": kind, "text": (text or "")[:80]})

    def caption(self, text: str, who: str = "Viola's", done: bool = True) -> None:
        """Viola's reply in a bubble next to the cursor (Viola answers in text on the laptop), or the user's words under the chip."""
        self._send({"type": "caption", "text": (text or "")[:600], "who": who, "done": bool(done)})

    def near(self, rect) -> None:
        """The next bubble goes beside this screen rectangle (left, top, right, bottom): what the question is about."""
        l, t, r, b = (int(v) for v in rect)
        self._send({"type": "near", "l": l, "t": t, "r": r, "b": b})

    def compose(self, text: str | None = "") -> None:
        """Opens the bar's input box (with this text in it), or closes it (None)."""
        self._send({"type": "compose", "open": text is not None, "text": text or ""})

    def mic(self, state: str, level: float = 0.0) -> None:
        """The microphone: "deaf" (nothing here can listen), "ready", "on" with its loudness, or "busy"."""
        self._send({"type": "mic", "state": state, "level": round(level, 2)})

    def words(self, text: str) -> None:
        """The words so far, while the user is speaking."""
        self._send({"type": "words", "text": text[:600]})

    def missed(self, text: str) -> None:
        """Speech that wasn't clear enough to act on: shown, not done."""
        self.caption(f"I heard \u201c{text[:80]}\u201d. Say it again, or touch the bar and type it.", "her", True)

    def heard(self, text: str, send: bool, more: bool = False) -> None:
        """What the user said, into the input box; send passes it on as if Enter had been pressed, more listens on."""
        self._send({"type": "heard", "text": text, "send": send, "more": more})

    def ask_him(self, ident: str, text: str, choices: list[str], rect=None, spots=None) -> None:
        """A question with answer buttons, beside rect (what it is about) or under the chips. spots: where each
        answer is on the screen (hovering its button shows it with the cursor)."""
        box = lambda r: [int(v) for v in r] if r else None  # noqa: E731
        self._send({"type": "ask", "id": ident, "text": (text or "")[:300], "choices": [c[:40] for c in choices][:4],
                    "rect": box(rect), "spots": [box(s) for s in (spots or [])]})

    def unask(self, ident: str = "") -> None:
        self._send({"type": "ask", "id": ident, "text": "", "choices": []})

    def stopped(self, step: str, why: str) -> None:
        """A step the rules refused, as a card under the chips ("'step' was stopped: why"); empty why clears it."""
        self._send({"type": "stopped", "step": (step or "")[:80], "why": (why or "")[:160]})

    def close(self) -> None:
        self.closed = True
        self._send({"op": "cancel"})
        self._send({"type": "close"})
        try:
            self.proc.stdin.close()
        except OSError:
            pass

        def reap():
            try:
                self.proc.wait(3)
            except Exception:
                self.proc.kill()
        threading.Thread(target=reap, daemon=True).start()


class _TkIndicator:
    """While Viola has the laptop: a bar at the top centre ("Viola has taken over the screen", the current task,
    Stop) and a thin violet glow round the whole screen. Drag the bar to the left or right edge and it tucks into a
    small tab; click the tab and it comes back. Never takes focus; the glow lets clicks through."""

    BG, ACCENT, SOFT, TEXT = "#141026", "#9D6BFF", "#CFC6EC", "#F8F6FF"

    def __init__(self, on_stop) -> None:
        self.q: queue.Queue = queue.Queue()
        self.on_stop = on_stop
        self.touched = 0.0  # bar clicks and drags do not count as screen input
        _on_ui(self._build)  # every takeover's windows live on the one UI thread (one Tk for the whole helper)

    @staticmethod
    def _no_focus(win, click_through: bool = False) -> None:
        try:
            win.update_idletasks()
            hwnd = _u32.GetParent(win.winfo_id()) or win.winfo_id()
            style = _u32.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x00000080  # NOACTIVATE | TOOLWINDOW
            if click_through:
                style |= 0x00000020 | 0x00080000  # TRANSPARENT | LAYERED
            _u32.SetWindowLongW(hwnd, -20, style)
            pref = ctypes.c_int(2)  # Windows 11 rounded corners
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            edge = ctypes.c_uint(0x00F65C8B)  # violet hairline border (COLORREF 0x00BBGGRR)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(edge), ctypes.sizeof(edge))
        except Exception:
            pass

    def _build(self, root) -> None:
        import tkinter as tk

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()

        # The glow round the whole screen: four soft, click-through edges (per-pixel alpha), breathing slowly.
        glow = [_GlowEdge(root, side, sw, sh) for side in ("top", "bottom", "left", "right")]

        bar = tk.Toplevel(root)
        bar.overrideredirect(True)
        bar.attributes("-topmost", True)
        bar.attributes("-alpha", 0.0)
        bar.configure(bg=self.BG)
        w, h = 460, 54
        pos = {"x": (sw - w) // 2, "y": 12, "docked": "", "ox": 0, "oy": 0, "moved": False}
        bar.geometry(f"{w}x{h}+{pos['x']}+{-h}")
        inner = tk.Frame(bar, bg=self.BG)
        inner.place(x=0, y=0, width=w, height=h)
        # Vee, Viola's mascot, working away on the left
        dot = tk.Canvas(inner, width=40, height=40, bg=self.BG, highlightthickness=0, cursor="hand2")
        dot.pack(side="left", padx=(12, 10))
        texts = tk.Frame(inner, bg=self.BG, cursor="hand2")
        texts.pack(side="left", fill="both", expand=True)
        title = tk.Label(texts, text="Viola  ·  Desktop", fg=self.TEXT, bg=self.BG,
                         font=("Segoe UI Variable Display Semibold", 10), anchor="w", cursor="hand2")
        title.pack(fill="x", pady=(8, 0))
        note = tk.Label(texts, text="Starting…", fg=self.SOFT, bg=self.BG, font=("Segoe UI Variable Text", 9),
                        anchor="w", cursor="hand2")
        note.pack(fill="x")

        def icon_button(draw, tip_bg, cursor):
            c = tk.Canvas(inner, width=30, height=30, bg=self.BG, highlightthickness=0, cursor=cursor)
            bgid = c.create_oval(1, 1, 29, 29, fill=self.BG, outline="")
            draw(c)
            c.bind("<Enter>", lambda _e: c.itemconfig(bgid, fill=tip_bg))
            c.bind("<Leave>", lambda _e: c.itemconfig(bgid, fill=self.BG))
            return c

        def draw_stop(c):  # a rounded square: stop
            c.create_rectangle(10, 10, 20, 20, fill="#FCA5A5", outline="#FCA5A5", width=2)

        def draw_move(c):  # four small arrows: move
            col, m = "#A39CC0", 15
            for (x1, y1, x2, y2) in ((m, 6, m, 24), (6, m, 24, m)):
                c.create_line(x1, y1, x2, y2, fill=col, width=1.6)
            for pts in ((m - 3, 9, m, 6, m + 3, 9), (m - 3, 21, m, 24, m + 3, 21),
                        (9, m - 3, 6, m, 9, m + 3), (21, m - 3, 24, m, 21, m + 3)):
                c.create_line(*pts, fill=col, width=1.6, capstyle="round", joinstyle="round")

        stop = icon_button(draw_stop, "#3A1D2A", "hand2")
        stop.pack(side="right", padx=(2, 12))
        grip = icon_button(draw_move, "#241F33", "fleur")
        grip.pack(side="right", padx=2)

        def do_stop(_e=None):
            self.touched = time.time()
            self.on_stop()

        stop.bind("<ButtonRelease-1>", do_stop)

        tab = tk.Toplevel(root)  # the tucked-away tab
        tab.overrideredirect(True)
        tab.attributes("-topmost", True)
        tab.attributes("-alpha", 0.9)
        tab.configure(bg=self.ACCENT, cursor="hand2")
        tab.withdraw()
        self._no_focus(bar)
        self._no_focus(tab)

        def ease(a, b, k):
            k = 1 - (1 - k) ** 3
            return a + (b - a) * k

        def slide(win, x0, y0, x1, y1, a0, a1, ms=220, then=None):
            steps = max(1, ms // 15)

            def frame(i=1):
                k = i / steps
                win.geometry(f"+{int(ease(x0, x1, k))}+{int(ease(y0, y1, k))}")
                win.attributes("-alpha", ease(a0, a1, k))
                if i < steps:
                    win.after(15, frame, i + 1)
                elif then:
                    then()
            frame()

        def press(e):
            self.touched = time.time()
            pos.update(ox=e.x_root - bar.winfo_x(), oy=e.y_root - bar.winfo_y(), moved=False)

        def move(e):
            self.touched = time.time()
            pos["moved"] = True
            pos["x"], pos["y"] = e.x_root - pos["ox"], max(0, e.y_root - pos["oy"])
            bar.geometry(f"+{pos['x']}+{pos['y']}")
            if self._self_det_open:
                det.geometry(f"+{pos['x']}+{pos['y'] + h + 6}")

        def release(_e):
            self.touched = time.time()
            if not pos["moved"]:
                toggle_details()
                return
            place_details()
            if pos["x"] < 24:
                dock("left")
            elif pos["x"] + w > sw - 24:
                dock("right")

        # Click the bar for steps, current task, queue and Open app.
        det = tk.Toplevel(root)
        det.overrideredirect(True)
        det.attributes("-topmost", True)
        det.attributes("-alpha", 0.0)
        det.configure(bg="#2A2340")
        det.withdraw()
        dbody = tk.Frame(det, bg=self.BG, padx=14, pady=10)
        dbody.pack(fill="both", expand=True, padx=1, pady=1)
        dgoal = tk.Label(dbody, text="", fg=self.TEXT, bg=self.BG, font=("Segoe UI Semibold", 10), anchor="w",
                         justify="left", wraplength=w - 40)
        dgoal.pack(fill="x")
        dsteps = tk.Frame(dbody, bg=self.BG)
        dsteps.pack(fill="x", pady=(6, 4))
        tk.Label(dbody, text="TASKS", fg="#6A6680", bg=self.BG, font=("Segoe UI Semibold", 8), anchor="w").pack(fill="x", pady=(6, 2))
        dtasks = tk.Frame(dbody, bg=self.BG)
        dtasks.pack(fill="x")
        open_btn = tk.Label(dbody, text="Open in Viola app  ↗", fg=self.SOFT, bg="#1D1A28", font=("Segoe UI Semibold", 9),
                            cursor="hand2", padx=10, pady=5)
        open_btn.pack(anchor="e", pady=(10, 0))
        open_btn.bind("<ButtonRelease-1>", lambda _e: (setattr(self, "touched", time.time()), _open_app()))
        self._self_det_open = False
        state = {"board": {}, "note": ""}

        def row(parent, color, text, fg):
            r = tk.Frame(parent, bg=self.BG)
            r.pack(fill="x", pady=1)
            tk.Label(r, text="●", fg=color, bg=self.BG, font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
            tk.Label(r, text=text[:70], fg=fg, bg=self.BG, font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x")

        def render():
            b = state["board"]
            cur = b.get("current") or {}
            dgoal.config(text=cur.get("label") or cur.get("goal") or "Waiting for what to do")
            for wdg in dsteps.winfo_children() + dtasks.winfo_children():
                wdg.destroy()
            for s in (cur.get("steps") or [])[-6:]:
                row(dsteps, "#4ADE80", "✓ " + s, "#B8B4C8")
            if cur.get("waiting"):
                row(dsteps, "#FFC857", "Waiting for you: " + cur["waiting"], "#FFE3A3")
            elif state["note"]:
                row(dsteps, self.SOFT, state["note"], self.TEXT)
            colors = {"running": "#A78BFA", "queued": "#6A6680", "done": "#4ADE80", "failed": "#F87171"}
            for task in (b.get("tasks") or [])[:5]:
                st = task.get("state", "queued")
                name = task.get("label") or " ".join((task.get("goal") or "").split()[:3])
                started = task.get("started") or 0
                timer = f"   {int(time.time() - started)}s" if st == "running" and started else ""
                urgent = " !" if task.get("priority") == "urgent" else ""
                row(dtasks, colors.get(st, "#6A6680"), f"{name}{urgent}{timer}", self.TEXT if st == "running" else "#9A96AB")
            if not b.get("tasks"):
                row(dtasks, "#6A6680", "No other tasks", "#6A6680")

        def place_details():
            if self._self_det_open:
                det.geometry(f"{w}x{det.winfo_reqheight()}+{bar.winfo_x()}+{bar.winfo_y() + h + 6}")

        def toggle_details():
            if self._self_det_open:
                self._self_det_open = False
                slide(det, det.winfo_x(), det.winfo_y(), det.winfo_x(), det.winfo_y() - 12, 0.96, 0.0, 150,
                      then=det.withdraw)
                return
            self._self_det_open = True
            render()
            det.deiconify()
            det.update_idletasks()
            self._no_focus(det)
            y0 = bar.winfo_y() + h + 6
            det.geometry(f"{w}x{det.winfo_reqheight()}+{bar.winfo_x()}+{y0 - 12}")
            slide(det, bar.winfo_x(), y0 - 12, bar.winfo_x(), y0, 0.0, 1.0, 200)

        self._render_board = lambda data: (state.update(board=data), render() if self._self_det_open else None,
                                           place_details())
        self._set_note = lambda text: state.update(note=text)

        def dock(side):
            if self._self_det_open:
                toggle_details()
            pos["docked"] = side
            pos["x"] = max(24, min(pos["x"], sw - w - 24))
            out = -w if side == "left" else sw
            slide(bar, bar.winfo_x(), bar.winfo_y(), out, bar.winfo_y(), 0.96, 0.0, 180, then=lambda: (
                bar.withdraw(),
                tab.geometry(f"10x72+{0 if side == 'left' else sw - 10}+{max(40, min(pos['y'], sh - 120))}"),
                tab.deiconify(), self._no_focus(tab)))

        def undock(_e=None):
            self.touched = time.time()
            side = pos["docked"]
            if not side:
                return
            pos["docked"] = ""
            tab.withdraw()
            bar.deiconify()
            start_x = -w if side == "left" else sw
            slide(bar, start_x, pos["y"], pos["x"], pos["y"], 0.0, 0.96, 240)

        # Only the move button drags (drop it at a side edge to tuck the bar away); a click anywhere else shows
        # the progress view.
        grip.bind("<ButtonPress-1>", press)
        grip.bind("<B1-Motion>", move)
        grip.bind("<ButtonRelease-1>", release)
        for wdg in (inner, texts, title, note, dot):
            wdg.bind("<ButtonRelease-1>", lambda _e: (setattr(self, "touched", time.time()), toggle_details()))
        tab.bind("<ButtonRelease-1>", undock)

        bar.deiconify()
        slide(bar, pos["x"], -h, pos["x"], pos["y"], 0.0, 0.96, 260)
        phase = {"t": 0.0}

        def tick() -> None:
            try:
                while True:
                    msg = self.q.get_nowait()
                    if isinstance(msg, tuple):  # ("board", data)
                        self._render_board(msg[1])
                        continue
                    if msg is None:
                        det.withdraw()

                        def gone():
                            for e in glow:
                                e.close()
                            for win in (bar, det, tab):
                                win.destroy()
                            self._render_board = self._set_note = None  # no widgets left reachable from here
                        for e in glow:
                            e.show(0)
                        tab.withdraw()
                        if bar.winfo_viewable():
                            slide(bar, bar.winfo_x(), bar.winfo_y(), bar.winfo_x(), -h, 0.96, 0.0, 200, then=gone)
                        else:
                            gone()
                        return
                    note.config(text=msg[:64])
                    self._set_note(msg)
            except queue.Empty:
                pass
            phase["t"] += 0.06  # a slow breathing glow and dot
            k = (math.sin(phase["t"] * 2.2) + 1) / 2
            for i, e in enumerate(glow):
                e.show(int(255 * (0.55 + 0.45 * ((math.sin(phase["t"] * 2.2 + i * 0.8) + 1) / 2))))
            draw_vee(time.time() - born)
            root.after(40, tick)

        import vee

        born = time.time()

        def draw_vee(t_):
            text = (state.get("note") or "").lower()
            if "paus" in text or "waiting for you" in text or "check" in text:
                mood = "waiting"
            elif not text or "waiting for what" in text or "starting" in text or "next instruction" in text:
                mood = "thinking"
            else:
                mood = "working"
            dot.delete("all")
            cell = 40 / 14
            for x, y, col in vee.vee_cells(mood, t_):
                dot.create_rectangle(x * cell, y * cell, (x + 1) * cell, (y + 1) * cell, fill=col, outline="")

        root.after(60, tick)

    def say(self, text: str) -> None:
        self.q.put(text)

    def rest(self, listening: bool) -> None:
        self.say("Glide on: listening, screen shared" if listening else "Glide on: ready, screen shared")

    def board(self, data: dict) -> None:
        self.q.put(("board", data))

    def close(self) -> None:
        self.q.put(None)


def _open_app(route: str = "tasks") -> None:
    """'Open in Viola app': the Viola Desktop app window (its Tasks screen shows the same progress); route
    "takeover" opens it calling Viola onto this laptop's screen; route "consent" opens permissions."""
    import socket
    import subprocess

    window = Path(os.getenv("VIOLA_ENGINE") or Path(__file__).parent / "desktop" / "viola.exe").with_name("ViolaDesktop.exe")
    if window.is_file():
        flag = {"takeover": "--takeover", "consent": "--consent"}.get(route, "--activity")
        subprocess.Popen([str(window), flag], cwd=window.parent, env={
            **os.environ, "VIOLA_MANAGED": "1", "VIOLA_PYTHON": str(Path(sys.executable).with_name("python.exe"))})
        return
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if route == "tasks":  # the app window is already open (minimized for the takeover): bring that one back
        mine = [h for h in windows_of("msedge") if window_info(h)[1].strip() == "Viola"]
        if mine and force_front(mine[0]):
            return
    try:
        with socket.create_connection(("127.0.0.1", 47617), timeout=0.5):
            pass
        url = "http://127.0.0.1:47617/" if route == "consent" else f"http://127.0.0.1:47617/#/{route}"
        if edge.exists():
            subprocess.Popen([str(edge), f"--app={url}", "--window-size=1100,800"])
        else:
            webbrowser.open(url)
    except OSError:
        _log("open app: Viola Desktop isn't serving the app (start Viola from the tray)")


class _BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]


_UI: dict = {"q": queue.Queue(), "thread": None}


def _ui_loop() -> None:
    """The helper's single Tk thread: builds and tears down takeover windows that are posted to it."""
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()

    def pump() -> None:
        try:
            while True:
                fn = _UI["q"].get_nowait()
                try:
                    fn(root)
                except Exception as e:  # noqa: BLE001
                    _log(f"ui: {e}")
        except queue.Empty:
            pass
        root.after(30, pump)

    root.after(30, pump)
    root.mainloop()


def _on_ui(fn) -> None:
    if _UI["thread"] is None or not _UI["thread"].is_alive():
        _UI["thread"] = threading.Thread(target=_ui_loop, name="viola-ui", daemon=True)
        _UI["thread"].start()
    _UI["q"].put(fn)


class _GlowEdge:
    """One screen edge: a violet glow fading inward (a premultiplied 32-bit layered window, click-through)."""

    DEPTH = 26

    def __init__(self, root, side: str, sw: int, sh: int) -> None:
        import tkinter as tk
        from PIL import Image

        d = self.DEPTH
        horizontal = side in ("top", "bottom")
        w, h = (sw, d) if horizontal else (d, sh)
        x, y = {"top": (0, 0), "bottom": (0, sh - d), "left": (0, 0), "right": (sw - d, 0)}[side]
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.geometry(f"{w}x{h}+{x}+{y}")
        self.win.update_idletasks()
        self.hwnd = _u32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
        ex = _u32.GetWindowLongW(self.hwnd, -20) | 0x00080000 | 0x00000020 | 0x08000000 | 0x00000080 | 0x00000008
        _u32.SetWindowLongW(self.hwnd, -20, ex)  # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW | TOPMOST
        self.win.attributes("-topmost", True)
        _u32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_uint]
        _u32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), x, y, w, h, 0x0010 | 0x0040)  # TOPMOST, NOACTIVATE|SHOW

        # Colour drifts violet -> magenta -> indigo along the edge; alpha falls off with distance from the edge.
        stops = [(139, 92, 246), (192, 132, 252), (99, 102, 241), (232, 121, 249), (139, 92, 246)]
        length = w if horizontal else h
        line = bytearray()
        for i in range(length):
            f = i / max(1, length - 1) * (len(stops) - 1)
            a, b = stops[int(f)], stops[min(int(f) + 1, len(stops) - 1)]
            k = f - int(f)
            line += bytes(int(a[c] + (b[c] - a[c]) * k) for c in range(3))
        fall = [int(255 * (1 - j / d) ** 2.2) for j in range(d)]  # 0 = at the screen edge
        img = Image.new("RGBA", (w, h))
        px = bytearray(w * h * 4)
        for yy in range(h):
            for xx in range(w):
                along = xx if horizontal else yy
                depth = {"top": yy, "bottom": h - 1 - yy, "left": xx, "right": w - 1 - xx}[side]
                al = fall[depth]
                r, g, b = line[along * 3: along * 3 + 3]
                o = (yy * w + xx) * 4
                px[o:o + 4] = bytes((b * al // 255, g * al // 255, r * al // 255, al))  # BGRA, premultiplied
        del img

        class BMI(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint32), ("w", ctypes.c_int32), ("h", ctypes.c_int32), ("planes", ctypes.c_uint16),
                        ("bits", ctypes.c_uint16), ("comp", ctypes.c_uint32), ("img", ctypes.c_uint32), ("xp", ctypes.c_int32),
                        ("yp", ctypes.c_int32), ("used", ctypes.c_uint32), ("imp", ctypes.c_uint32)]

        gdi = ctypes.windll.gdi32
        gdi.CreateCompatibleDC.restype = ctypes.c_void_p
        gdi.CreateDIBSection.restype = ctypes.c_void_p
        gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        _u32.GetDC.restype = ctypes.c_void_p
        self.screen_dc = _u32.GetDC(None)
        self.dc = gdi.CreateCompatibleDC(ctypes.c_void_p(self.screen_dc))
        bits = ctypes.c_void_p()
        bmi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bmp = gdi.CreateDIBSection(ctypes.c_void_p(self.dc), ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        ctypes.memmove(bits, bytes(px), len(px))
        gdi.SelectObject(self.dc, bmp)
        self.pos, self.size = wintypes.POINT(x, y), wintypes.SIZE(w, h)
        self.last = -1
        self.show(0)

    def close(self) -> None:
        try:
            ctypes.windll.gdi32.DeleteDC(ctypes.c_void_p(self.dc))
            _u32.ReleaseDC(None, ctypes.c_void_p(self.screen_dc))
        except Exception:  # noqa: BLE001
            pass
        self.win.destroy()

    def show(self, alpha: int) -> None:
        alpha = max(0, min(255, alpha))
        if alpha == self.last:
            return
        self.last = alpha
        blend = _BLEND(0, 0, alpha, 1)  # AC_SRC_OVER, AC_SRC_ALPHA
        _u32.UpdateLayeredWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        src = wintypes.POINT(0, 0)
        _u32.UpdateLayeredWindow(self.hwnd, self.screen_dc, ctypes.byref(self.pos), ctypes.byref(self.size), self.dc,
                                 ctypes.byref(src), 0, ctypes.byref(blend), 2)  # ULW_ALPHA


# --- Detect manual clicks, typing and app switches during a takeover ---

_VKS = [1, 2, 4] + list(range(0x08, 0xFF))


def _cursor_on_us() -> bool:
    pt = wintypes.POINT()
    _u32.GetCursorPos(ctypes.byref(pt))
    hwnd = _u32.WindowFromPoint(pt)
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid() or pid.value in _BAR_PIDS


TALK_APPS = {"violadesktop.exe", "claude.exe"}  # chat commands do not count as taking control


def _cursor_on_talk_app() -> bool:
    pt = wintypes.POINT()
    _u32.GetCursorPos(ctypes.byref(pt))
    root = _u32.GetAncestor(_u32.WindowFromPoint(pt), 2)  # GA_ROOT
    return window_info(root)[0] in TALK_APPS


_BAR_PIDS: set[int] = set()  # exclude clicks on the takeover bar


PLAIN_KEYS = {"notepad.exe", "blender.exe"}  # apps that mix up quick Unicode keystrokes ("Thanks" arrived as "ssssss"); more are learned


def _type_unicode(text: str, stop=lambda: False, soft: bool = True, burst: int = 1, real: bool = False, gap: float = 0.0) -> bool:
    """Keystrokes for any text (SendInput, Unicode): what a terminal or Claude Code receives as typing.
    real: the keyboard's own keys where it has them, the rest (Tamil, emoji) one at a time.
    gap: seconds from one key to the next, for a chosen speed.
    stop() is asked before every key; True only when everything was typed."""
    caps = bool(real and _u32.GetKeyState(0x14) & 1)

    def plain(ch: str) -> tuple[int, bool] | None:
        """(key, with shift) when this keyboard has the character."""
        if not real or len(ch) != 1 or ord(ch) > 126 or ord(ch) < 32:
            return None
        code = _u32.VkKeyScanW(ctypes.c_wchar(ch))
        if code & 0xFFFF == 0xFFFF or (code >> 8) & 0xFF not in (0, 1):
            return None
        shift = bool((code >> 8) & 1)
        return code & 0xFF, shift != caps if ch.isalpha() else shift

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def events(ch: str) -> list:
        if ch == "\n":  # Shift+Enter adds a line without sending or running the text
            seq = [(0x10, 0), (0x0D, 0), (0x0D, 2), (0x10, 2)] if soft else [(0x0D, 0), (0x0D, 2)]
            return [INPUT(type=1, ki=KEYBDINPUT(wVk=v, dwFlags=f)) for v, f in seq]
        if key := plain(ch):
            seq = [(key[0], 0), (key[0], 2)]
            if key[1]:
                seq = [(0x10, 0), *seq, (0x10, 2)]
            return [INPUT(type=1, ki=KEYBDINPUT(wVk=v, wScan=_u32.MapVirtualKeyW(v, 0), dwFlags=f)) for v, f in seq]
        raw = ch.encode("utf-16-le")
        return [INPUT(type=1, ki=KEYBDINPUT(wScan=int.from_bytes(raw[i:i + 2], "little"), dwFlags=f))
                for i in range(0, len(raw), 2) for f in (4, 4 | 2)]

    text = text.replace("\r\n", "\n")
    at, began = 0, time.time()
    while at < len(text):  # allow Stop between short bursts
        while gap and (left := began + at * gap - time.time()) > 0 and not stop():
            time.sleep(min(left, 0.03))
        if stop():
            return False
        part = text[at:at + burst]
        if real:
            odd = next((i for i, ch in enumerate(part) if ch != "\n" and plain(ch) is None), None)
            part = part if odd is None else part[:odd] or part[:1]
        big = next((i for i, ch in enumerate(part) if ord(ch) > 0xFFFF), None)  # an emoji is two keystrokes: never in a burst
        part = part if big is None else part[:big] or part[:1]
        at += len(part)
        ins = [e for ch in part for e in events(ch)]
        _u32.SendInput(len(ins), (INPUT * len(ins))(*ins), ctypes.sizeof(INPUT))
        if not gap:
            time.sleep(0.004)
    return True


def _speed(wpm) -> float:
    """The asked typing speed in words a minute, 0 when none was asked for."""
    try:
        return max(0.0, float(wpm or 0))
    except (TypeError, ValueError):
        return 0.0


# --- The session ------------------------------------------------------------------------------------------

# What each mode may do. Enforced here, on the laptop, whatever the server or the model asks for.
MODES = {
    "observe": {"read", "wait", "mode"},                                 # read only
    "guide": {"read", "wait", "mode", "tap", "click_at"},                # point only, the user clicks
    "background": {"read", "wait", "mode", "tap", "type", "set", "undo", "redo", "tabs", "unlock_app"},  # keep the foreground window in front
    "drive": None,                                                       # everything (the safety checks still apply)
}
# Wait at most this long for the screen to react and settle.
REACT = {"script": 0.5, "effect": 0.5, "copy_grade": 0.5, "clip": 1.0, "tap": 1.2, "click_at": 1.2, "type": 0.2, "set": 0.3, "undo": 0.3, "redo": 0.3, "drag_at": 0.8, "draw": 0.6, "write": 0.6, "key": 1.0, "scroll": 0.6, "back": 1.5, "open_url": 6.0,
         "open_path": 2.5, "open_app": 1.0, "window": 0.6, "tabs": 0.8, "drag": 0.8, "wait": 5.0}


_event32 = ctypes.WinDLL("kernel32", use_last_error=True)
_event32.CreateEventW.restype = ctypes.c_void_p
_event32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_event32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_event32.OpenEventW.restype = ctypes.c_void_p
_event32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_event32.SetEvent.argtypes = _event32.CloseHandle.argtypes = [ctypes.c_void_p]


def _close_event():
    return _event32.CreateEventW(None, False, False, rf"Local\{paths.TAG}Takeover")


class Session:
    def __init__(self, sid: str, url: str = "", goal: str = "", room: str = "", start_id: str = "") -> None:
        self.lease = acting.take()
        try:
            self._begin(sid, url, goal, room, start_id)
        except BaseException:
            self.lease.close()  # else no other Viola could work until this one is closed
            raise

    def _begin(self, sid: str, url: str, goal: str, room: str, start_id: str) -> None:
        self.sid, self.ended, self.room, self.goal = sid, False, room, goal
        self.start_id = self.last_id = start_id
        self.ran: dict[str, dict | None] = {}  # command id -> what it led to: each id runs once, however it arrived
        self.contact, self.online = time.time(), bool(LINK and LINK.up)
        self.reader: Reader | None = None
        self.halt = False  # stop requested during an action
        self.idle = False  # manual input is safe between tasks
        self.busy, self.quiet_since, self.user_seq, self.user_activity = True, 0.0, 0, ""
        self.col = None if sync_paths.for_laptop() else _me().collection("laptop_screen")
        self.work: queue.Queue = queue.Queue()
        self.started = self.active = time.time()
        self.indicator = Indicator(lambda: self.finish("Stopped by the user."))
        self.him: queue.Queue = queue.Queue()  # user input from native hooks
        self.indicator.on_him = self._he_did
        self.indicator.on_esc = lambda: None if self.idle else self.finish("Stopped by the user (Esc twice).")
        self.indicator.on_typed = self._typed
        self.indicator.on_answer = self._answered
        self.mic_lock = threading.Lock()
        self.said, self.mic = ("", 0.0), None  # the last spoken words and when; the recording that is running
        if sync_paths.local():
            self.indicator.on_mic = self._mic
            import hear

            self.speaker = None
            self.indicator.mic("ready" if hear.can() else "deaf")
            self._listen_from_the_start(goal)
        self.asking: dict | None = None  # the question in the bubble: id, kind, what each answer means
        self.tamil = False  # the user's last words were Tamil: the answer buttons are too
        self.card: threading.Timer | None = None
        self.indicator.say(f"Starting: {goal}" if goal else "On the laptop, waiting for what to do")
        threading.Thread(target=self._worker, args=(url,), name="viola-laptop-screen", daemon=True).start()
        if self.col is not None and not sync_paths.local():
            self.listener = self.col.document("cmd").on_snapshot(self._on_cmd)
        threading.Thread(target=self._watch_him, name="viola-notice", daemon=True).start()
        threading.Thread(target=self._watch_close, name="viola-close", daemon=True).start()
        self.board_watch = _me().collection("screen").document("board").on_snapshot(
            lambda docs, _c, _t: [self.indicator.board(d.to_dict() or {}) for d in docs])

    def _typed(self, text: str) -> None:
        """A task or an answer typed in the bar's box: to the brain, whose reply comes back as a caption."""
        text = " ".join((text or "").split())[:2000]
        if not text:
            return
        self.tamil = bool(TAMIL.search(text))
        spoken = text == self.said[0] and time.time() - self.said[1] < 5
        if not (LINK and LINK.send({"t": "typed", "session": self.sid, "text": text, "spoken": spoken})):
            self.indicator.caption("I couldn't reach Viola just now. Try again in a moment.", "her", True)

    def _listen_from_the_start(self, goal: str) -> None:
        """He can speak as soon as Glide is on, also when a typed task started it."""
        import hear

        if os.getenv("VIOLA_LISTEN") != "0" and hear.can():
            threading.Thread(target=self._mic, args=("start",), daemon=True).start()

    def _mic(self, what: str) -> None:
        """The microphone in the bar, one press after the other. Whatever goes wrong here, the bar goes on."""
        with self.mic_lock:
            try:
                self._press_mic(what)
            except Exception as e:  # noqa: BLE001
                print(f"[hear] {what}: {type(e).__name__}: {str(e)[:120]}", flush=True)

    def _press_mic(self, what: str) -> None:
        """Start listening, stop and write it down, or forget it."""
        import brains
        import hear
        import pc_ears
        import voice_model

        if what == "start":
            if self.ended:
                return
            if self.mic:
                self.mic.cancel(replaced=True)
            if not hear.can():
                self.indicator.caption(hear.NO_EARS, "her", True)
                return
            self.indicator.mic("ready")
            self.speaker = self.speaker or pc_ears.Speaker()

            def own() -> bool:
                """Does the model on this PC write down what he says?"""
                try:
                    return bool(not brains.ears() and voice_model.writer())
                except OSError:
                    return False
            own()  # it takes two seconds to wake up: before he speaks
            self.mic = hear.Take(self.indicator, self._heard, self._early, stay=True, speaker=self.speaker,
                                 pc=lambda: pc_ears.Ears(free=not brains.ears() and not own()) if pc_ears.program() else None)
            if self.ended:  # Glide was closed in the meantime
                self.mic.cancel()
        elif self.mic:
            self.mic.cancel() if what == "cancel" else self.mic.stop()

    def _heard(self, text: str, problem: str, more: bool) -> bool:
        """The words of one phrase: on their way like typed ones. While a question is open only "stop" and "no" count: a misheard
        "yes" never approves anything. Returns whether to go on listening."""
        if problem:
            self.indicator.caption(problem, "her", True)
        text = " ".join(text.split())[:2000]
        if not text:
            return False
        self.said = (text, time.time())
        if self.asking and not self.asking.get("phone"):
            if re.fullmatch(r"(?:please )?(?:stop|cancel|no|don'?t|venam|vendam|வேணாம்|வேண்டாம்|நிறுத்து)(?: it| that)?[.!]?", text, re.I):
                self._typed(text)
            else:
                self.indicator.caption("Please press your answer. I don't take a spoken yes.", "her", True)
            return more
        self.indicator.heard(text, True, more)
        return more

    def _early(self, part: str) -> None:
        """The first part of a sentence that is still being spoken ("open Chrome and ..."): it can start already."""
        if (not self.asking or self.asking.get("phone")) and LINK:
            LINK.send({"t": "typed", "session": self.sid, "text": part, "early": True})

    def ask_from_server(self, m: dict) -> None:
        """The server waits for the user's answer (a send or delete to approve, carry on after the user used the screen): Viola's
        bubble beside the button with the answers, and the shield chip while a step waits for the user's yes."""
        kind, ident = str(m.get("kind") or "action"), str(m.get("id") or "")
        phone = m.get("device") == "phone"  # the phone's question, shown here as well: it holds up nothing on this PC
        if phone and self.asking and not self.asking.get("phone"):
            return
        reader, rect = self.reader, None
        if reader and not phone:
            if m.get("n"):
                rect = reader.rects.get(int(m["n"]))
            if rect is None and reader.needs_yes and time.time() - reader.needs_yes[2] < 90:
                rect = reader.needs_yes[1]
        if kind == "continue":
            choices = ["தொடரு", "நிறுத்து"] if self.tamil else ["Carry on", "Stop"]
            text = m.get("text") or "You started using the screen. Should I carry on?"
        else:
            more = ["இந்த சாட்டுக்கு", "எப்போதும்"] if self.tamil else ["For this chat", "Always"]
            choices = ["சரி", *(more if m.get("more") else ()), "வேண்டாம்"] if self.tamil else ["Yes", *(more if m.get("more") else ()), "No"]
            what = str(m.get("label") or "").strip()
            text = m.get("text") or (f"Shall I press \u201c{what[:60]}\u201d?" if what else "Shall I do this?")
            self.indicator.chip("check", "உங்கள் சரிக்காகக் காத்திருக்கிறேன்" if self.tamil else "Waiting for your yes")
        self.asking = {"id": ident, "kind": kind, "chip": kind != "continue", "more": bool(m.get("more")), "phone": phone}
        self.indicator.ask_him(ident, text, choices, rect=rect)

    def unask_from_server(self, ident: str) -> None:
        """The question is over (answered by voice, timed out, stopped): the bubble and the shield go."""
        a = self.asking
        if a and (not ident or a["id"] == ident):
            self.asking = None
            self.indicator.unask(a["id"])
            if a.get("chip"):
                self.indicator.chip("", "")

    def _answered(self, ident: str, i: int, text: str) -> None:
        """The user pressed an answer in Viola's bubble (the user's own click: the engine takes no injected ones)."""
        a = self.asking
        if not a or a["id"] != ident or self.ended:
            return
        self.asking = None
        if a.get("chip"):
            self.indicator.chip("", "")
        if a["kind"] == "pick":  # which of the things with one name: the user's words to Viola's
            said = a["say"][i] if i < len(a["say"]) else text
            self._typed(said)
            return
        if not (LINK and LINK.send({"t": "answer", "session": self.sid, "id": ident, "yes": i == 0 or bool(a.get("more")) and i in (1, 2),
                                    "scope": ("", "chat", "always")[i] if a.get("more") and i < 3 else ""})):
            self.indicator.caption("I couldn't reach Viola just now. Try again in a moment.", "Viola's", True)

    def _pick(self, reader: Reader) -> None:
        """Several things here have the name the user used: Viola's bubble beside them, an answer for each (hovering one
        shows it with the cursor)."""
        what, found, at = reader.ambiguous
        if time.time() - at > 5 or len(found) < 2:
            return
        rects = [r for _n, r in found]
        names = where_words(rects, self.tamil)
        ident = f"pick-{int(time.time() * 1000)}"
        self.asking = {"id": ident, "kind": "pick",
                       "say": [f'{name} "{what}" (number {n})' for name, (n, _r) in zip(names, found)]}
        union = (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))
        text = f'எந்த "{what}"?' if self.tamil else f'Which "{what}" do you mean?'
        self.indicator.ask_him(ident, text, names, rect=union, spots=rects)

    def _refused(self, c: dict, err: str | None) -> None:
        """A step the rules refused for good: a card on the bar, after a moment (an unlock may follow at once)."""
        if self.card:
            self.card.cancel()
            self.card = None
        if c.get("action") == "unlock_app" and not err:
            self.indicator.stopped("", "")
            return
        why = rule_refusal(err)
        if not why:
            return
        note = str(c.get("note") or "").removeprefix("Now: ").strip()
        step = note or {"tap": "Pressing", "type": "Typing", "key": "Keys", "click_at": "Clicking", "drag_at": "Dragging",
                        "set": "Setting a value"}.get(str(c.get("action")), str(c.get("action") or ""))
        self.card = threading.Timer(1.5, lambda: self.ended or self.indicator.stopped(step, why))
        self.card.daemon = True
        self.card.start()

    def _he_did(self, what: str) -> None:
        """Watch for user input. Ignore the bar and chat apps. Count scrolling only in the target window."""
        if self.idle or not self.quiet_since or self.reader is None or self.reader.mode != "drive":
            return
        if what.startswith("typed"):
            if foreground()[1] in TALK_APPS:
                return
        elif _cursor_on_us() or _cursor_on_talk_app():
            return
        elif what == "scrolled":
            pt = wintypes.POINT()
            _u32.GetCursorPos(ctypes.byref(pt))
            if _u32.GetAncestor(_u32.WindowFromPoint(pt), 2) != self.reader.target:
                return
        self.him.put(what)

    def _watch_him(self) -> None:
        """Report manual input or app changes at most every four seconds so the agent can pause."""
        was_down: set = set()
        fg_exe, last_told = "", 0.0
        while not self.ended:
            time.sleep(0.05)
            self._notice_screen()
            hooks, did = getattr(self.indicator, "hooks", False), ""
            while not self.him.empty():
                did = did or self.him.get_nowait()
            if (self.busy or not self.quiet_since) and not did:
                was_down = {vk for vk in _VKS if _u32.GetAsyncKeyState(vk) & 0x8000}
                fg_exe = foreground()[1]
                continue
            if self.idle or self.reader and self.reader.mode != "drive":
                was_down = {vk for vk in _VKS if _u32.GetAsyncKeyState(vk) & 0x8000}
                fg_exe = foreground()[1]
                continue  # idle or expecting manual input
            now = time.time()
            down = {vk for vk in _VKS if _u32.GetAsyncKeyState(vk) & 0x8000}
            new = down - was_down
            was_down = down
            what = did
            talking = foreground()[1] in TALK_APPS  # chat input
            if not hooks and new and now - self.quiet_since > 0.3 and now - self.indicator.touched > 1.0:
                if new & {1, 2, 4}:
                    if not _cursor_on_us() and not _cursor_on_talk_app():
                        what = "clicked on the screen"
                elif not talking:
                    what = "typed on the keyboard"
            exe = foreground()[1]
            if not what and exe != fg_exe and now - self.quiet_since > 1.5 and exe not in ("", "python.exe", "pythonw.exe", "viola.exe") \
                    and exe not in TALK_APPS:
                what = f"switched to {exe.replace('.exe', '')}"
            fg_exe = exe
            if what and now - last_told > 4:
                last_told = now
                self.user_seq += 1
                self.user_activity = f"The user {what}"
                self.indicator.say("You're using it: paused, asking you")
                if self.col is None:
                    self._post({"session": self.sid, "cmd_id": self.last_id, "user_seq": self.user_seq,
                                "user_activity": self.user_activity, "partial": True})
                    continue
                if LINK and LINK.send({"t": "state", "session": self.sid, "user_seq": self.user_seq,
                                       "user_activity": self.user_activity, "partial": True}):
                    continue
                try:
                    self.col.document("state").set({"user_seq": self.user_seq, "user_activity": self.user_activity,
                                                    "session": self.sid}, merge=True)
                except Exception as e:  # noqa: BLE001
                    _log(f"notice failed: {e}")

    def _notice_screen(self) -> None:
        """Between actions: which app the user selected, and whether the target window changed by itself (about once a second,
        less often when nothing happens). Kept in memory; the server gets the last app switches with the next picture."""
        now = time.time()
        if now < getattr(self, "_look_at", 0) or not self.reader or self.ended:
            return
        self._look_at = now + getattr(self, "_every", 1.0)
        hwnd, exe, title = foreground()
        ours = exe in ("", "python.exe", "pythonw.exe", "viola.exe") or class_of(hwnd) in SHELL_CLASSES
        if not ours and (hwnd, title) != getattr(self, "_front", None):
            self._front = (hwnd, title)
            what = "a private window" if "SENSITIVE" in verdict(exe, title) else f"{app_name(hwnd)}: {title[:60]}"
            self.reader.ring.note(f"in front: {what}")
            self._tell_at = now + 0.8  # a page needs a moment to load
        if self.idle and now >= getattr(self, "_tell_at", now + 1) and LINK and (LINK.up or self.col is None):
            self._tell_at = float("inf")
            threading.Thread(target=lambda: LINK.send({"t": "context", **self.context()}), daemon=True).start()
        newest = self.reader.ring.newest()
        if self.busy or self.idle or newest is None or newest.hwnd != self.reader.target:
            return
        if self.reader.change(newest.grid)[0]:
            self._every = 1.0
            newest.outdated = True
        else:
            self._every = min(3.0, getattr(self, "_every", 1.0) + 0.1)

    def context(self) -> dict:
        """Read the foreground window for the next answer without disturbing a running task."""
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            reader = Reader()
            reader.target = 0 if self.idle else self.reader.target if self.reader else 0
            snap = reader.snapshot("front")
            shot = None
            if self.room and "SENSITIVE WINDOW" not in snap["screen"]:  # share with the live model only on calls
                try:
                    shot = screenshot(reader.seen, reader.rects)[0]
                except Exception:  # noqa: BLE001
                    pass
        return {"session": self.sid, "app": snap["app"], "title": snap["title"], "screen": snap["screen"][:4000], "shot": shot}

    def _watch_close(self) -> None:
        """The Viola window shows this takeover and can close it: both through one named Windows event, which exists
        exactly as long as the takeover is live."""
        event = _close_event()
        while not self.ended:
            if _event32.WaitForSingleObject(event, 250) == 0:
                self.finish("Stopped by the user.")
        _event32.CloseHandle(event)

    def _on_cmd(self, docs, _c, _t) -> None:
        for d in docs:
            self.take(d.to_dict() or {})

    def take(self, c: dict) -> None:
        """A command from either way (direct link or Firestore). Each id runs once: a repeat after a reconnect only
        gets the old answer again."""
        cid = c.get("id")
        if c.get("session") != self.sid or not cid or self.ended:
            return
        self.contact = time.time()
        if cid in self.ran:
            if self.ran[cid]:
                self._post(self.ran[cid])
            return
        self.last_id = cid
        self.ran[cid] = None
        for old in list(self.ran)[:-60]:
            del self.ran[old]
        if c.get("action") == "say":
            self.idle = bool(c.get("idle"))
            if self.idle and self.reader and self.reader.core:
                threading.Thread(target=self.reader.core.ask, args=("rest",), daemon=True).start()  # nothing is captured
            if self.idle and not (c.get("note") or "").startswith("Live ("):  # "Live (observe)...": the mode matters
                self.indicator.rest(bool(c.get("call")))
                self._tell_at = time.time()
            else:
                self.indicator.say(c.get("note") or "")
            return
        if c.get("action") == "halt":  # "stop": drop what is running and what was still to come, stay live
            self.halt = True
            while not self.work.empty():
                self.ran.pop(self.work.get_nowait().get("id"), None)
            return
        self.idle = False
        if c.get("action") == "end":  # stop now, also in the middle of an action
            self.finish(c.get("text") or "Done.")
            return
        self.work.put(c)

    def _worker(self, url: str) -> None:
        try:
            self._work_until_stopped(url)
        finally:
            self.lease.close()

    def _work_until_stopped(self, url: str) -> None:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            reader = self.reader = Reader()
            reader.point = self.indicator.point if hasattr(self.indicator, "point") else reader.point
            reader.mark = getattr(self.indicator, "mark", reader.mark)
            reader.aim = getattr(self.indicator, "aim", reader.aim)
            reader.stopped = lambda: self.ended or self.halt
            reader.core = self.indicator if getattr(self.indicator, "hooks", None) is not None and self.indicator.ready.is_set() else None
            err = open_target(url=url) if url else None
            if url and not err:
                reader.follow_browser()
                reader.settle(reader.look(), 5.0)
            self.report(reader, self.start_id, err, state="ready")
            self.quiet_since, self.busy = time.time(), False
            while not self.ended:
                if LINK:
                    if LINK.up:
                        self.contact = time.time()
                    if LINK.up != self.online:  # display connection changes
                        self.online = LINK.up
                        self.indicator.say("Connected again" if LINK.up else "Connection lost, reconnecting")
                if time.time() - self.contact > LOST_SECONDS:  # a real failure, not "no task for a while"
                    self.finish("Ended: lost contact with the server for 15 minutes.")
                    break
                try:
                    c = self.work.get(timeout=1)
                except queue.Empty:
                    continue
                self.busy, self.halt = True, False
                if c.get("note"):
                    self.indicator.say(f"Now: {c['note']}" if c.get("action") != "read" else c["note"])
                a, err, t0 = c.get("action"), None, time.perf_counter()
                allowed = MODES.get(reader.mode)
                before = None if a in ("read", "mode", "unlock_app") else reader.look()
                in_front = foreground()[0]
                try:
                    if self.col is None and (self.ended or not sync_paths.current(c)):
                        err = "Refused: this screen command expired."
                    elif allowed is not None and a not in allowed:
                        err = f"Refused: {reader.mode} mode doesn't allow {a}."
                    elif c.get("blind") and not (window_info(reader.target)[0] == c["blind"] and foreground()[1] in {c["blind"]} | TALK_APPS | FOCUS_THIEVES and getattr(self, "last_out", None)):
                        err = "Refused: another program is in front now."
                    else:
                        err = (None if c.get("blind") else reader.fresh(c)) or self._do(reader, a, c)
                except Exception as e:  # noqa: BLE001
                    err = f"{a} failed: {str(e)[:120]}"
                if self.ended:
                    break
                try:  # what the bar shows about it: a refused step, a question about which thing, or the question is over
                    self._refused(c, err)
                    if err and "things here are called" in err and reader.ambiguous:
                        self._pick(reader)
                    elif not err and a not in ("read", "wait") and (self.asking or {}).get("kind") == "pick":
                        self.unask_from_server(self.asking["id"])
                except Exception as e:  # noqa: BLE001
                    _log(f"bar update failed: {type(e).__name__}: {str(e)[:80]}")
                if c.get("blind") and err is None:  # it does the same whatever the screen shows: nothing to read
                    time.sleep(0.06)
                    self._pass_on(c, True, t0)
                    self.quiet_since, self.busy = time.time(), False
                    continue
                if a == "script" and c.get("more") and err is None and self._pass_on({**c, "live": False}, True, t0):
                    self.quiet_since, self.busy = time.time(), False  # Blender itself said that it is done: the next script needs no look
                    continue
                t1, moved = time.perf_counter(), None
                if a in REACT and (err is None or a == "wait"):
                    edits = a in ("type", "set", "effect", "copy_grade", "undo", "redo")  # these have already checked that the change is there
                    # a page that takes long to react: the bar says so (its second chip) until it has
                    shown: list[bool] = []
                    slow = threading.Timer(1.5, lambda: shown.append(True) or self.indicator.chip("slow", "Waiting for the page…"))
                    slow.daemon = True
                    slow.start()
                    brief = c.get("next") == "keys"  # shortcuts in a row: a short look after each, the whole screen after the last
                    try:
                        moved = reader.settle(before, min(REACT[a], 0.35) if brief else REACT[a], n=c.get("n") if a == "tap" else None,
                                              **({"calm": 0.08} if brief or edits and (c.get("live") or c.get("more")) else {}))
                    finally:
                        slow.cancel()
                        if shown:
                            self.indicator.chip("", "")
                    if a == "tap" and not moved and foreground()[0] == in_front and reader.again(c):  # it said yes and did nothing
                        moved = reader.settle(before, REACT[a], n=c.get("n"))
                    if foreground()[0] != in_front:  # a window closed or opened before the waiting even began (a slide show ended)
                        moved = True
                if c.get("next") == "keys" and err is None and foreground()[0] == in_front and self._pass_on(c, moved, t0):
                    self.quiet_since, self.busy = time.time(), False
                    continue
                self.report(reader, c["id"], err, look=c.get("look") or "", moved=moved, live=bool(c.get("live")),
                            ms={"act": round((t1 - t0) * 1000), "settle": round((time.perf_counter() - t1) * 1000)})
                self.quiet_since, self.busy = time.time(), False

    def _pass_on(self, c: dict, moved: bool | None, began: float) -> bool:
        """Answer a step that only a shortcut or plain typing follows, without reading the whole screen. False when nothing
        happened and that matters: then the full look decides."""
        last = getattr(self, "last_out", None)
        quiet = c.get("action") in ("type", "set") or c.get("action") == "key" and key_sequence(c.get("keys") or "").lower() in MOVES
        if not last or c.get("live") or not (moved or quiet):
            return False
        out = {**last, "cmd_id": c["id"], "ok": True, "error": None, "moved": True, "events": [], "user_seq": self.user_seq,
               "user_activity": self.user_activity, "did": self.__dict__.pop("did", ""), "ms": {"act": round((time.perf_counter() - began) * 1000)}}
        out.pop("zoom", None)
        self.ran[c["id"]] = out
        self._post(out)
        return True

    def _do(self, reader: Reader, a: str, c: dict) -> str | None:
        """One action; None when it was carried out, else why not."""
        if c.get("live") and a not in ("read", "mode", "open_app", "open_url", "window", "unlock_app", "undo", "redo"):
            if refused := reader.his_window():
                return refused
        if a not in ("read", "wait", "mode") and reader.mode != "guide":
            reader.mark(None)  # work goes on: what was pointed at is old. Something only said in the room leaves the box there
        if a == "clip":
            return reader.clip(int(c.get("to") or 0))
        if a == "copy_grade":
            return reader.copy_grade(c.get("from"), c.get("to"))
        if a == "script":
            err = reader.blender(str(c.get("text") or ""))
            self.did = "measured in Blender: " + getattr(reader, "done_there", "") if getattr(reader, "done_there", "") else ""
            return err
        if a == "effect":
            return reader.effect(str(c.get("on") or "")[:60])
        if a == "tap" and " > " in str(c.get("on") or ""):
            return reader.menu(str(c["on"]))
        for name, number in (("on", "n"), ("to", "to")):  # "the Design tab" -> its number
            if c.get(name) and isinstance(c[name], str) and (name == "on" or a == "drag"):
                found = reader.find(c[name], a)
                if isinstance(found, str):
                    return found
                c[number] = found
        if a in ("tap", "click_at") and (held := {"ctrl": 0xA2, "shift": 0xA0}.get(str(c.get("hold") or "").lower())):
            _u32.keybd_event(held, _u32.MapVirtualKeyW(held, 0), 0, 0)  # one more, or all up to here, into the selection
            try:
                return reader.click_at(c) if a == "click_at" else reader.tap(c.get("n"), False, True)
            finally:
                _u32.keybd_event(held, _u32.MapVirtualKeyW(held, 0), 2, 0)
        if a == "tap":
            if err := reader.by_place(c):
                return err
            return reader.tap(c.get("n"), bool(c.get("approved_order")), bool(c.get("click")),
                              "double" if c.get("double") else "right" if c.get("right") else "")
        if a == "click_at":
            return reader.click_at(c)
        if a == "type":
            r = reader.rects.get(int(c["n"])) if str(c.get("n") or "").isdigit() else None
            # a box of several lines keeps an Enter as an empty line: whoever asked for one is told
            self.did = "several lines" if r and r[3] - r[1] > 75 else ""
            text = reader.passage(c["text_of"]) if c.get("text_of") else c.get("text") or ""
            if speed := _speed(c.get("wpm")):
                return reader.type_at(c.get("n"), text, speed, bool(c.get("text_of")))
            return reader.type(c.get("n"), text, c.get("how") or "", c.get("old") or "")
        if a == "set" and (isinstance(c.get("values"), dict) or c.get("at") or c.get("light") is not None):
            there = reader._on_video(c) if c.get("at") else {}
            if isinstance(there, str):
                return there
            boxes = {**there, **(c.get("values") or {})}
            if c.get("light") is None:
                return reader.set_many(boxes)
            err, self.did = reader.expose(boxes, c["light"], str(c.get("at") or "")), reader.lit
            return err
        if a == "set":
            return reader.set_value(c.get("n"), str(c.get("value", "")))
        if a in ("undo", "redo"):
            said = reader.undo(a == "undo")
            if said.startswith(("Refused", "NOT EXACT")):
                return said
            self.did = said
            return None
        if a == "drag_at":
            return reader.drag_at(c)
        if a == "draw":
            return reader.draw(c)
        if a == "zoom":
            return reader.zoom(c)
        if a == "drag" and c.get("to") in (None, "") and c.get("x2") is not None:  # a thing with a number to a spot of the picture
            return reader.drag_at(c)
        if a == "key":
            return reader.key(c.get("keys") or c.get("text") or "", c.get("times") or 1)
        if a == "write":
            return reader.write(c.get("text") or "")
        if a == "mode":
            mode = c.get("mode") or ""
            if mode not in MODES:
                return f"Unknown mode {mode!r}."
            reader._pick()
            reader.mode, reader.shown = mode, 0
            self.indicator.say({"observe": "Watching only", "guide": "Showing you where", "background":
                                "Working in the background", "drive": "On the laptop"}[mode])
            return None
        if a == "unlock_app":
            names = unlock_names(c.get("app") or "")
            if not c.get("approved_order"):
                return "Refused: unlocking an app needs user approval and the security code."
            if not names:
                return f"Refused: {c.get('app')!r} isn't an app Viola knows how to unlock."
            UNLOCKED.update(names)
            UNLOCK_USED[0] = time.time()
            _log(f"session {self.sid}: unlocked {sorted(names)} for this takeover")
            for h in real_windows():  # work in it now
                if window_info(h)[0] in names:
                    reader.target = h
                    reader.front()
                    break
            return None
        if a == "scroll":
            return reader.scroll(c.get("dir") or "down", c.get("amount") or "", c.get("n"))
        if a == "drag":
            return reader.drag(c.get("n"), c.get("to"))
        if a == "back":
            return reader.key("alt+left")
        if a == "window":
            reader.done_there = ""
            err = reader.window(c.get("do") or "", c.get("app") or c.get("keep") or "")
            self.did = "measured: " + reader.done_there if getattr(reader, "done_there", "") else ""
            return err
        if a == "open_app":
            return reader.open_app(c.get("app") or "")
        if a == "tabs":
            return reader.tabs(c.get("do") or "", c.get("keep") or "", c.get("match") or "")
        if a in ("open_url", "open_path"):
            err = open_target(url=c.get("url") or "", path=c.get("path") or "")
            if a == "open_url" and not err:
                reader.follow_browser()
            return err
        return None if a in ("read", "wait") else f"Unknown action {a}"

    def report(self, reader: Reader, cmd_id: str, err: str | None, state: str = "running", look: str = "",
               moved: bool | None = None, ms: dict | None = None, live: bool = False) -> None:
        """What the screen shows now, as one numbered frame: the next action must be decided on this one."""
        t0 = time.perf_counter()
        snap = reader.snapshot(look)
        t1 = time.perf_counter()
        if live:  # send the answer before the picture so the next command can interrupt
            last = reader.ring.newest()
            if moved is not None and last and last.hwnd == reader.seen and eye.content(snap["screen"]) not in ("", last.text):
                moved = True
            out = {"cmd_id": cmd_id, "ok": err is None, "error": err, "pkg": snap["app"], "screen": snap["screen"], "shot": None,
                   "state": state, "session": self.sid, "fid": last.fid if last else None, "captured": time.time(), "capture": "follows",
                   "readable": snap.get("readable", True), "moved": moved, "mode": reader.mode, "events": [],
                   "user_seq": self.user_seq, "user_activity": self.user_activity, "did": self.__dict__.pop("did", ""),
                   "ms": {**(ms or {}), "read": round((t1 - t0) * 1000)}}
            self.ran[cmd_id] = out
            self._post(out)
            if not self.work.empty():
                return
        shot, capture, frame = None, "ok", None
        if "SENSITIVE WINDOW" in snap["screen"]:
            capture = "hidden: a private window (passwords, banking or private browsing)"
        else:
            try:
                shot, frame = screenshot(reader.seen, reader.rects, reader.ring.next_id(), reader.core)
                if shot is None:
                    capture = "unavailable: Windows returned a black picture (locked screen or protected window)"
            except Exception as e:  # noqa: BLE001
                capture = f"unavailable: {type(e).__name__}"
                _log(f"screenshot failed: {type(e).__name__}: {str(e)[:80]}")
        if frame is None:
            frame = eye.Frame(reader.ring.next_id(), time.time(), reader.seen, (0, 0, 0, 0), 1.0)
        last = reader.ring.newest()
        frame.grid, frame.labels, frame.front = reader.look(), dict(reader.labels), foreground()[0]
        frame.text = eye.content(snap["screen"])
        if moved is not None and last and last.hwnd == frame.hwnd and frame.text:
            if last.text != frame.text:
                moved = True  # the list tells: also a menu, which is a small window of its own
            elif moved:
                part, share = reader.change(last.grid, frame.grid)
                spot, reader.spot = getattr(reader, "spot", None), None
                chosen = part and spot and part[0] - 20 <= spot[0] <= part[2] + 20 and part[1] - 20 <= spot[1] <= part[3] + 20
                if share < 0.004 and not chosen:
                    moved = False  # same list, and only an outline or a caret moved: the action led to nothing
        reader.ring.push(frame)
        since = getattr(self, "_told_at", self.started)
        self._told_at = time.time()
        out = {"cmd_id": cmd_id, "ok": err is None, "error": err, "pkg": snap["app"], "screen": snap["screen"], "shot": shot,
               "state": state, "session": self.sid, "fid": frame.fid, "captured": frame.at, "capture": capture,
               "readable": snap.get("readable", True), "moved": moved, "mode": reader.mode, "events": reader.ring.since(since)[-5:],
               "user_seq": self.user_seq, "user_activity": self.user_activity, "did": self.__dict__.pop("did", ""),
               "ms": {**(ms or {}), "read": round((t1 - t0) * 1000), "shot": round((time.perf_counter() - t1) * 1000)}}
        if reader.zoomed and shot:
            out["zoom"] = reader.zoom_picture()
        if live:
            out["late"] = True  # the same answer again, now with its picture
        if cmd_id and (not live or self.col is None):
            self.ran[cmd_id] = out
        self.last_out = out
        self._post(out)

    def _post(self, out: dict) -> None:
        if self.col is None:
            try:
                if LINK and not self.ended:
                    LINK.send({"t": "state", **out})
            except Exception as e:
                _log(f"sync report failed: {type(e).__name__}")
            return
        if LINK and LINK.send({"t": "state", **out}):
            return
        try:
            self.col.document("state").set({**out, "at": firestore.SERVER_TIMESTAMP})
        except Exception as e:  # noqa: BLE001
            _log(f"report failed: {e}")

    def finish(self, reason: str) -> None:
        if self.ended:
            return
        self.ended = True
        UNLOCKED.clear()  # an unlock lasts one takeover
        stay.free("laptop")
        if self.reader:
            self.reader.edits.forget()  # so do the texts kept for undo
        for w_ in (getattr(self, "listener", None), getattr(self, "board_watch", None)):
            try:
                w_.unsubscribe()
            except Exception:
                pass
        if self.mic:
            self.mic.cancel()  # nothing listens once Glide is off
        if getattr(self, "speaker", None):
            self.speaker.close()
        if sync_paths.local():
            import voice_model

            voice_model.release()  # it needs most of a gigabyte
        if self.mic:
            self.mic.cancel()  # nothing listens once Glide is off
        if getattr(self, "speaker", None):
            self.speaker.close()
        self.indicator.close()
        if reason.startswith("Stopped by the user"):  # Stop on the bar also ends the call the takeover was started with
            call = _event32.OpenEventW(2, False, rf"Local\{paths.TAG}TakeoverCall")  # EVENT_MODIFY_STATE
            if call:
                _event32.SetEvent(call)
                _event32.CloseHandle(call)
        if self.col is None:
            if LINK:
                LINK.send({"t": "state", "state": "ended", "reason": reason, "session": self.sid,
                           "cmd_id": self.last_id})
            _log(f"session {self.sid} ended: {reason}")
            return
        if LINK:
            LINK.send({"t": "state", "state": "ended", "reason": reason, "session": self.sid})
        try:
            self.col.document("state").set({"state": "ended", "reason": reason, "session": self.sid,
                                            "at": firestore.SERVER_TIMESTAMP}, merge=True)
        except Exception:
            pass
        _log(f"session {self.sid} ended: {reason}")


SHOT_WIDTH = 1280


def _monitor_rect(hwnd: int) -> tuple[int, int, int, int]:
    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    mon = _u32.MonitorFromWindow(wintypes.HWND(hwnd), 2)  # nearest
    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    _u32.GetMonitorInfoW(mon, ctypes.byref(mi))
    r = mi.rcMonitor
    return r.left, r.top, r.right, r.bottom


def _gdi_types() -> None:
    """64-bit handles: give the GDI calls pointer-sized types once."""
    g, vp = ctypes.windll.gdi32, ctypes.c_void_p
    if getattr(_gdi_types, "done", False):
        return
    _u32.GetWindow.restype, _u32.GetWindow.argtypes = vp, [vp, ctypes.c_uint]
    _u32.GetWindowDC.restype, _u32.GetWindowDC.argtypes = vp, [vp]
    _u32.ReleaseDC.argtypes = [vp, vp]
    _u32.PrintWindow.argtypes = [vp, vp, ctypes.c_uint]
    g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = vp, [vp]
    g.CreateCompatibleBitmap.restype, g.CreateCompatibleBitmap.argtypes = vp, [vp, ctypes.c_int, ctypes.c_int]
    g.SelectObject.restype, g.SelectObject.argtypes = vp, [vp, vp]
    g.GetDIBits.argtypes = [vp, vp, ctypes.c_uint, ctypes.c_uint, vp, vp, ctypes.c_uint]
    g.DeleteObject.argtypes = [vp]
    g.DeleteDC.argtypes = [vp]
    _gdi_types.done = True


def _covered(hwnd: int) -> bool:
    """True when a visible window in front overlaps a good part of the target window."""
    _gdi_types()
    me = wintypes.RECT()
    if not hwnd or not _u32.GetWindowRect(hwnd, ctypes.byref(me)) or _u32.IsIconic(hwnd):
        return False
    area = max(1, (me.right - me.left) * (me.bottom - me.top))
    h = _u32.GetWindow(hwnd, 3)  # GW_HWNDPREV: windows above the target, nearest first
    while h:
        if _u32.IsWindowVisible(h) and not _u32.IsIconic(h) and _really_shown(h) and class_of(h) not in SHELL_CLASSES:
            o = wintypes.RECT()
            _u32.GetWindowRect(h, ctypes.byref(o))
            w = min(me.right, o.right) - max(me.left, o.left)
            t = min(me.bottom, o.bottom) - max(me.top, o.top)
            if w > 0 and t > 0 and w * t > area * 0.25 and window_info(h)[1]:
                return True
        h = _u32.GetWindow(h, 3)
    return False


def _window_image(hwnd: int):
    """The window's own picture even when it is behind others (PrintWindow, full content)."""
    from PIL import Image

    g = ctypes.windll.gdi32
    r = wintypes.RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return None
    _gdi_types()
    hdc = _u32.GetWindowDC(hwnd)
    mem = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mem, bmp)
    try:
        if not _u32.PrintWindow(hwnd, mem, 2):  # PW_RENDERFULLCONTENT
            return None

        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]
        bmi = BMI(biSize=ctypes.sizeof(BMI), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not g.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0):
            return None
        img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
        return None if img.getextrema() == ((0, 0), (0, 0), (0, 0)) else img.copy()
    finally:
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        _u32.ReleaseDC(hwnd, hdc)


def _shown_part(hwnd: int) -> tuple[int, int, int, int]:
    """Where the target window is on its monitor; a small dialog: the whole monitor, with what's around it."""
    r = wintypes.RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    ml, mt, mr, mb = _monitor_rect(hwnd)
    part = max(ml, r.left), max(mt, r.top), min(mr, r.right), min(mb, r.bottom)
    return part if part[2] - part[0] >= 200 and part[3] - part[1] >= 150 else (ml, mt, mr, mb)


def _private_rects() -> list[tuple]:
    out = []
    for h in real_windows():
        exe, title = window_info(h)
        if exe in SENSITIVE_APPS or SENSITIVE_TITLE.search(title or ""):
            r = wintypes.RECT()
            _u32.GetWindowRect(h, ctypes.byref(r))
            out.append((r.left, r.top, r.right, r.bottom))
    return out


def _core_shot(core, hwnd: int, rects: dict) -> dict | None:
    """The same picture from the native core (about four times faster). None: do it in Python."""
    boxes = [[n, *map(int, box)] for n, box in rects.items()]
    if _covered(hwnd):
        got = core.ask("shot", **{"from": "window"}, hwnd=hwnd, boxes=boxes, width=SHOT_WIDTH)
        if got:
            return got
    return core.ask("shot", **{"from": "screen"}, rect=_shown_part(hwnd), hide=_private_rects(), boxes=boxes, width=SHOT_WIDTH)


def screenshot(hwnd: int, rects: dict, fid: int = 0, core=None) -> tuple[str | None, "eye.Frame | None"]:
    """Capture the target window (JPEG, base64, at most 1280 px wide) and the frame that maps its pixels
    back to the desktop. Sensitive windows are blacked out; the numbered elements of the last read are drawn where
    they are, so the model's numbers match the picture. (None, None) when Windows gives no picture."""
    if core:
        got = _core_shot(core, hwnd, rects)
        if got and got.get("black"):
            return None, None
        if got:
            return got["jpeg"], eye.Frame(fid, time.time(), hwnd, tuple(got["rect"]), got["scale"], boxes=dict(rects))
    import base64
    import io

    from PIL import Image, ImageDraw, ImageFont, ImageGrab

    win = None
    r = wintypes.RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    covered = _covered(hwnd)
    if covered:  # capture the target window directly when obscured
        win = _window_image(hwnd)
        left, top = r.left, r.top
    if not covered or win is None:
        left, top, right, bottom = _shown_part(hwnd)
        img = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).convert("RGB")
        if not any(hi for _lo, hi in img.getextrema()):
            return None, None
    else:
        img = win
    place = (left, top, left + img.width, top + img.height)
    draw = ImageDraw.Draw(img)
    for l, t, rr, b in ([] if covered and win is not None else _private_rects()):
        draw.rectangle((l - left, t - top, rr - left, b - top), fill=(0, 0, 0))
    scale = SHOT_WIDTH / max(1, img.width)
    if scale < 1:
        img = img.resize((SHOT_WIDTH, round(img.height * scale)), Image.LANCZOS)
    else:
        scale = 1.0
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("seguisb.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    for n, (l, t, r, b) in rects.items():
        x0, y0, x1, y1 = ((l - left) * scale, (t - top) * scale, (r - left) * scale, (b - top) * scale)
        if x1 <= 0 or y1 <= 0 or x0 >= img.width or y0 >= img.height or x1 - x0 < 2:
            continue
        draw.rectangle((x0, y0, x1, y1), outline=(236, 72, 153), width=1)
        label = str(n)
        w = draw.textlength(label, font=font) + 6
        lx, ly = max(0, x0), max(0, y0 - 15 if y0 >= 15 else y0)
        draw.rectangle((lx, ly, lx + w, ly + 15), fill=(236, 72, 153))
        draw.text((lx + 3, ly), label, fill=(255, 255, 255), font=font)
    buf = io.BytesIO()
    for q in (62, 48, 36):
        buf.seek(0)
        buf.truncate()
        img.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() < 330_000:
            break
    return base64.b64encode(buf.getvalue()).decode("ascii"), eye.Frame(fid, time.time(), hwnd, place, scale, boxes=dict(rects))


CURRENT: dict = {"session": None}
LINK: "screen_link.Client | sync_paths.Laptop | None" = None


def _hello() -> dict:
    """Told to the server on every (re)connect: a takeover that is still on goes on where it was."""
    s_ = CURRENT.get("session")
    live = s_ if s_ and not s_.ended else None
    return {"session": live.sid if live else "", "room": live.room if live else "", "host": os.environ.get("COMPUTERNAME", "")}


def _from_server(m: dict) -> None:
    kind = m.get("t")
    s_ = CURRENT.get("session")
    if kind == "cmd":
        if s_:
            s_.take(m)
    elif kind == "start":
        def go() -> None:
            try:
                out = {"ok": True, **start(m.get("session", ""), m.get("url", ""), m.get("goal", ""), m.get("room", ""))}
            except Exception as e:  # noqa: BLE001
                out = {"ok": False, "error": str(e)[:150]}
            LINK.send({"t": "reply", "id": m.get("id"), **out})
        threading.Thread(target=go, daemon=True).start()
    elif kind == "context":
        def tell() -> None:
            live = s_ if s_ and not s_.ended and s_.sid == m.get("session") else None
            try:
                out = live.context() if live else {}
            except Exception as e:  # noqa: BLE001
                _log(f"context failed: {type(e).__name__}: {str(e)[:80]}")
                out = {}
            LINK.send({"t": "reply", "id": m.get("id"), **out})
        threading.Thread(target=tell, daemon=True).start()
    elif kind == "ping":
        LINK.send({"t": "reply", "id": m.get("id"), "at": m.get("at")})
    elif not s_ or s_.ended:
        return
    elif kind == "ask":  # the brain waits for an answer: the bubble with the answers
        s_.ask_from_server(m)
    elif kind == "unask":
        s_.unask_from_server(str(m.get("id") or ""))
    elif kind == "caption":
        s_.indicator.caption(str(m.get("text") or ""), "him" if m.get("who") == "him" else "her", bool(m.get("done", True)))
    elif kind == "compose":
        s_.indicator.compose(m.get("text", ""))
    elif kind == "title":
        s_.indicator.title(str(m.get("text") or ""))


def start_sync() -> None:
    """Listen once for targeted starts and steps in the Windows daemon."""
    global LINK

    def begin(cmd: dict) -> None:
        start(cmd["session"], cmd.get("url", ""), cmd.get("goal", ""), cmd.get("room", ""), cmd["id"])

    if LINK is None:
        LINK = sync_paths.Laptop(sync_paths.endpoint(), lambda: CURRENT.get("session"), begin)
        import atexit
        atexit.register(LINK.close)


def start_link() -> None:
    """The direct line to the server (screen_link.py), kept up in the background. Without it: Firestore."""
    global LINK
    if sync_paths.local():  # the brain runs in this same program: no network in between
        LINK = LINK or screen_link.pair()[1].start(_from_server)
        return
    if sync_paths.for_laptop():
        start_sync()
        return
    if LINK is None:
        link = screen_link.Client(_from_server, _hello, _log)
        LINK = link if link.start() else None


def _consent_path() -> Path:
    """Return the consent file path, honoring VIOLA_CONSENT_FILE when set."""
    custom = (os.environ.get("VIOLA_CONSENT_FILE") or "").strip()
    if not custom and os.environ.get("VIOLA_DATA"):
        return paths.data("consent.json")
    if custom:
        return Path(custom)
    local = os.environ.get("LOCALAPPDATA") or ""
    if not local:
        return Path.home() / ".local" / "share" / "Viola" / "consent.json"
    return Path(local) / "Viola" / "consent.json"


def consent() -> dict:
    """Read first-run PC consent; missing or broken data means nothing is allowed."""
    none = {"screen": False, "control": False, "mic": False}
    try:
        data = json.loads(_consent_path().read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return none
    if not isinstance(data, dict):
        return none
    v = data.get("v")
    if isinstance(v, bool) or v != 1:
        return none
    return {
        "screen": data.get("screen") is True,
        "control": data.get("control") is True,
        "mic": data.get("mic") is True,
    }


def start(session: str, url: str = "", goal: str = "", room: str = "", start_id: str = "") -> dict:
    """laptop_daemon job "screen_start": one session at a time; a new one replaces the old."""
    allowed = consent()
    if not (allowed["screen"] and allowed["control"]):
        try:
            _open_app("consent")
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(
            "Viola isn't allowed to see and use this PC yet. Open the Viola window on the PC "
            "and press Allow for the screen and for mouse and keyboard."
        )
    if sync_paths.for_laptop() and not start_id:
        return {"error": "Start the takeover through sync."}
    old = CURRENT.get("session")
    if old and not old.ended and old.sid == session:
        return {"started": session}  # the same start came both ways
    if old and not old.ended:  # the server starts one session at a time: an open one is stale (e.g. it restarted)
        old.finish("Replaced by a new takeover.")
        time.sleep(0.6)  # its worker lets go of the desktop lock
    UNLOCKED.clear()
    stay.free("laptop")
    CURRENT["session"] = Session(session, url, goal, room, start_id)
    _log(f"session {session} started")
    tuck_viola_app(bool(room))
    return {"started": session}


def tuck_viola_app(on_call: bool = False) -> None:
    """Like the phone: when Viola takes over, the app window (the call) goes out of the way, minimized, and only the
    small top bar shows. The call keeps going; "Open in Viola app" on the bar brings it back."""
    for h in real_windows():
        exe = window_info(h)[0]
        if is_viola_app(h) and (exe == "msedge.exe" or on_call):  # keep chat visible when started there
            _u32.ShowWindow(h, 6)  # SW_MINIMIZE


def stop() -> dict:
    s = CURRENT.get("session")
    if s and not s.ended:
        s.finish("Stopped.")
    return {"stopped": True}


def start_hotkey() -> None:
    """Win+Alt+V starts a laptop takeover in the Viola app."""
    def loop() -> None:
        u32 = ctypes.windll.user32
        if not u32.RegisterHotKey(None, 0x5601, 0x0001 | 0x0008 | 0x4000, 0x56):  # Alt|Win|NoRepeat, V
            _log("takeover hotkey Win+Alt+V is taken by another app")
            return
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam == 0x5601:  # WM_HOTKEY
                _log("takeover hotkey pressed")
                _open_app("takeover")

    threading.Thread(target=loop, daemon=True, name="viola-hotkey").start()
