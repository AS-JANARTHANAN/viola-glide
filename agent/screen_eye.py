"""Viola's eyes on the laptop: fast element reading, change detection, a short memory of what happened on screen,
terminal recognition, and the checks that stop an old picture from causing a click in the wrong place.

Ideas from freefall (github.com/walidboulanouar/freefall, MIT licence): the luma-grid frame gate, the bounded ring
of timestamped frames, and judging a target against the newest frame before acting. Rewritten for Viola (Windows,
UI Automation, PIL).

Nothing here leaves the laptop: frames stay in memory, eight at most, and only while a takeover is on.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import app_keys
import guard
import number_box

GRID = (256, 160)
LEVEL = 8  # brightness steps a point must move to count as changed
CARET = 3  # fewer changed points than this is a blinking text cursor, not a change


# --- Change detection -------------------------------------------------------------------------------------

def grid(img):
    """A 256 x 160 brightness sample of a picture: cheap to keep and compare."""
    return img.convert("L").resize(GRID, 0)


def _moved(a, b):
    """White where the two samples differ, black elsewhere."""
    from PIL import ImageChops

    return ImageChops.difference(a, b).point([0] * (LEVEL + 1) + [255] * (255 - LEVEL))


def changed(a, b, skip: tuple | None = None) -> tuple[float, float, float, float] | None:
    """The part that differs, as fractions (left, top, right, bottom); None when the two look the same.
    skip: a part that doesn't count (a pressed button's own outline or colour is not a result)."""
    if a is None or b is None:
        return (0.0, 0.0, 1.0, 1.0)
    diff, (w, h) = _moved(a, b), GRID
    if skip:
        box = (max(0, int(skip[0] * w) - 2), max(0, int(skip[1] * h) - 2), min(w, int(skip[2] * w) + 3), min(h, int(skip[3] * h) + 3))
        if box[2] > box[0] and box[3] > box[1]:
            diff.paste(0, box)
    if diff.histogram()[255] < CARET:
        return None
    left, top, right, bottom = diff.getbbox()
    return left / w, top / h, right / w, bottom / h


def share(a, b) -> float:
    """How much of the picture differs, 0 to 1."""
    return 1.0 if a is None or b is None else _moved(a, b).histogram()[255] / (GRID[0] * GRID[1])


def content(screen: str) -> str:
    """The element list without what focus alone changes: to tell a result from an outline moving."""
    return re.sub(r", focused(?=[,\]])", "", "\n".join(ln for ln in screen.splitlines() if ln[:1].isdigit() or ln[:1] in "|-"))


@dataclass
class Frame:
    fid: int
    at: float
    hwnd: int
    rect: tuple  # the picture's place on the desktop: left, top, right, bottom
    scale: float  # picture pixels per desktop pixel
    grid: object = field(repr=False, default=None)
    labels: dict = field(repr=False, default_factory=dict)
    boxes: dict = field(repr=False, default_factory=dict)
    text: str = field(repr=False, default="")

    def to_desktop(self, x: float, y: float) -> tuple[int, int]:
        return round(self.rect[0] + x / self.scale), round(self.rect[1] + y / self.scale)


class Ring:
    """The last few frames a decision was made on, plus what he did on screen meanwhile (app switches, changes)."""

    def __init__(self, size: int = 8) -> None:
        self.frames: deque[Frame] = deque(maxlen=size)
        self.events: deque[tuple[float, str]] = deque(maxlen=20)
        self.lock = threading.Lock()
        self.n = 0

    def push(self, frame: Frame) -> Frame:
        with self.lock:
            self.frames.append(frame)
        return frame

    def next_id(self) -> int:
        with self.lock:
            self.n += 1
            return self.n

    def get(self, fid) -> Frame | None:
        with self.lock:
            return next((f for f in reversed(self.frames) if f.fid == fid), None)

    def newest(self) -> Frame | None:
        with self.lock:
            return self.frames[-1] if self.frames else None

    def note(self, text: str) -> None:
        with self.lock:
            if not self.events or self.events[-1][1] != text:
                self.events.append((time.time(), text))

    def since(self, t: float) -> list[str]:
        with self.lock:
            return [f"{time.strftime('%H:%M:%S', time.localtime(at))} {what}" for at, what in self.events if at > t]


# --- Fast reading (one cached UI Automation query instead of walking node by node) --------------------------

ROLE = {50000: "button", 50031: "button", 50004: "field", 50005: "link", 50011: "menu", 50007: "item", 50019: "tab",
        50002: "check", 50013: "radio", 50003: "dropdown", 50024: "tree", 50029: "row", 50020: "text", 50030: "doc",
        50035: "header", 50015: "slider", 50006: "image", 50016: "number"}
DOC, EDIT, TAB = 50030, 50004, 50019
_P = dict(id=30011, help=30013, name=30005, kind=30003, off=30022, pw=30019, value=30045, focus=30008, enabled=30010, toggle=30086,
          selected=30079, keys=30006, access=30007)


@dataclass
class Node:
    element: object = field(repr=False)
    kind: int = 0
    name: str = ""
    value: str = ""
    password: bool = False
    enabled: bool = True
    focused: bool = False
    on: bool = False
    selected: bool = False
    rect: tuple = (0, 0, 0, 0)
    hint: str = ""  # for a control with no name: its tooltip, or what its maker called it
    keys: str = ""  # a menu entry's shortcut
    top: bool = False  # in an open menu, drop-down or small panel over the window


_client = threading.local()


def _uia():
    """(IUIAutomation, cache request, condition) for this thread."""
    if not getattr(_client, "ready", None):
        from uiautomation import uiautomation as ua

        c = ua._AutomationClient.instance()
        u = c.IUIAutomation
        try:  # a window that doesn't answer must not freeze her: give up after 3 s
            u2 = u.QueryInterface(c.UIAutomationCore.IUIAutomation2)
            u2.ConnectionTimeout = 2000
            u2.TransactionTimeout = 3000
        except Exception:  # noqa: BLE001
            pass
        cache = u.CreateCacheRequest()
        for p in (30001, *_P.values()):
            cache.AddProperty(p)
        tree = cache.Clone()
        tree.AddProperty(30070)
        tree.TreeScope = 7  # with everything inside, in one question
        _client.tree = tree
        _client.ready = (u, cache, u.CreatePropertyCondition(_P["off"], False))
    return _client.ready


_PREFIX = re.compile(r"^(?:m_|_+)|^(?:btn|button|cb|chk|lbl|label|txt|edit|frame|combo|slider|icon|action|ui|the)(?=[A-Z_\d])|"
                     r"(?:btn|button|widget|control|icon|container|frame|label)$", re.I)


def hint_of(help_text: str, automation_id: str) -> str:
    """Words for a control without a name: its tooltip, else its maker's id ("main.bar.btnSafeArea" -> "Safe Area")."""
    text = " ".join((help_text or "").split())
    if any(c.isalpha() for c in text):
        return text[:60]
    # "~": the maker's own name for it, which the user may never have seen
    last = re.split(r"[.:/\\#]", (automation_id or "").strip())[-1]
    for _ in range(2):
        last = _PREFIX.sub("", last).strip("_- ")
    words = " ".join(re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[_\-]+", " ", last).split())
    # numbers, hashes and generated ids say nothing
    return "~" + words[:50] if len(re.findall(r"[A-Za-z]", words)) >= 3 and not re.search(r"\d{4,}|[0-9a-f]{8,}|^radix|^react", words, re.I) else ""


def _node(el) -> Node:
    get = el.GetCachedPropertyValue
    r = el.CachedBoundingRectangle
    value = get(_P["value"])
    named = str(get(_P["name"]) or "")
    keys = ""
    if get(_P["kind"]) == 50011:
        named, keys = app_keys.keys_of(named, str(get(_P["keys"]) or ""), str(get(_P["access"]) or ""))
    return Node(el, int(get(_P["kind"]) or 0), " ".join(named.split()),
                " ".join(value.split()) if isinstance(value, str) else "", bool(get(_P["pw"])),
                get(_P["enabled"]) is not False, get(_P["focus"]) is True, get(_P["toggle"]) == 1,
                get(_P["selected"]) is True, (r.left, r.top, r.right, r.bottom),
                "" if any(c.isalnum() for c in named) else hint_of(str(get(_P["help"]) or ""), str(get(_P["id"]) or "")), keys)


COLLAPSED = 0  # ExpandCollapseState of a closed drop-down


def _number_box(el, r) -> Node | None:
    """A small nameless frame that holds one number: a box to put a value in, not a label."""
    get = el.GetCachedPropertyValue
    if get(_P["kind"]) != 50025 or get(_P["name"]) or not 8 <= r.bottom - r.top <= 44 or r.right - r.left > 160:
        return None
    kids = el.GetCachedChildren()
    texts = [k for i in range(kids.Length if kids else 0) if (k := kids.GetElement(i)).GetCachedPropertyValue(_P["name"])]
    said = str(texts[0].GetCachedPropertyValue(_P["name"])).strip() if len(texts) == 1 else ""
    if not number_box.NUMBER.fullmatch(said) or texts[0].GetCachedPropertyValue(_P["kind"]) != 50020:
        return None
    name = number_box.name_of("", str(get(_P["id"]) or "")) or "Number"
    return Node(texts[0], 50016, name, said, enabled=get(_P["enabled"]) is not False, rect=(r.left, r.top, r.right, r.bottom))


def _qt_nodes(root, limit: int) -> list[Node]:
    """A Qt window, read with its frames: Qt also lists what is scrolled out of its panel and the entries of closed
    drop-downs, as if they lay on top of the panels next to them. Only what can be seen and pressed is kept."""
    out: list[Node] = []

    def walk(el, clip: tuple) -> None:
        kids = el.GetCachedChildren()
        for i in range(kids.Length if kids else 0):
            if len(out) >= limit:
                return
            kid = kids.GetElement(i)
            get, r = kid.GetCachedPropertyValue, kid.CachedBoundingRectangle
            if get(_P["off"]) is True:
                continue
            x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            if r.right > r.left and clip[0] <= x < clip[2] and clip[1] <= y < clip[3]:
                if box := _number_box(kid, r):
                    out.append(box)
                    continue
                out.append(_node(kid))
            if get(_P["kind"]) == 50003 and get(30070) == COLLAPSED:
                continue
            empty = r.right <= r.left or r.bottom <= r.top
            inner = clip if empty else (max(clip[0], r.left), max(clip[1], r.top), min(clip[2], r.right), min(clip[3], r.bottom))
            if inner[0] < inner[2] and inner[1] < inner[3]:
                walk(kid, inner)

    r = root.CachedBoundingRectangle
    walk(root, (r.left, r.top, r.right, r.bottom))
    said = [x for x in out if x.kind == 50020 and any(c.isalpha() for c in x.name)]
    for box in (x for x in out if x.kind == 50016):  # what its label says on the screen goes before its maker's name for it
        l, t, _r, b = box.rect
        # a box its maker left nameless: also a label further left, with its slider in between
        near = [x for x in said if abs(x.rect[1] + x.rect[3] - t - b) < 24 and -6 <= l - x.rect[2] < (300 if box.name == "Number" else 40)]
        if near:
            box.name = number_box.name_of(max(near, key=lambda x: x.rect[2]).name, "")
    return out


def _class_of(hwnd: int) -> str:
    import ctypes

    name = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(hwnd), name, 64)
    return name.value


def read_window(hwnd: int, limit: int = 3000) -> list[Node]:
    u, cache, cond = _uia()
    if _class_of(hwnd).startswith("Qt"):
        try:
            return _qt_nodes(u.ElementFromHandle(hwnd).BuildUpdatedCache(_client.tree), limit)
        except Exception:  # noqa: BLE001
            pass  # the plain list still says most of it
    found = u.ElementFromHandle(hwnd).FindAllBuildCache(7, cond, cache)
    return [_node(found.GetElement(i)) for i in range(min(found.Length, limit))]


def read_inside(node: Node, limit: int = 3000) -> list[Node]:
    _u, cache, cond = _uia()
    found = node.element.FindAllBuildCache(4, cond, cache)  # descendants only
    return [_node(found.GetElement(i)) for i in range(min(found.Length, limit))]


def page_of(nodes: list[Node]) -> Node | None:
    """A browser window's page: the biggest document on screen (Chrome keeps empty ones around)."""
    docs = [n for n in nodes if n.kind == DOC and n.rect[2] - n.rect[0] > 50 and n.rect[3] - n.rect[1] > 50]
    return max(docs, key=lambda n: ((n.rect[2] - n.rect[0]) * (n.rect[3] - n.rect[1]), bool(n.name)), default=None)


def element_at(x: int, y: int) -> tuple[str, int, int]:
    """(name, control type, process id) of what is under a point right now; name "" when it has none."""
    import ctypes.wintypes as w

    u, _c, _k = _uia()
    el = u.ElementFromPoint(w.POINT(x, y))
    return " ".join(str(el.CurrentName or "").split()), int(el.CurrentControlType), int(el.CurrentProcessId)


def focused() -> str:
    """The name of what has the keyboard now."""
    u, _c, _k = _uia()
    return " ".join(str(u.GetFocusedElement().CurrentName or "").split())


def focused_secret() -> bool:
    """The keyboard is in a password field right now."""
    try:
        return bool(_uia()[0].GetFocusedElement().CurrentIsPassword)
    except Exception:  # noqa: BLE001
        return False


# --- Terminals --------------------------------------------------------------------------------------------

TERMINALS = {"windowsterminal.exe", "conhost.exe", "openconsole.exe", "powershell.exe", "pwsh.exe", "cmd.exe"}
def redact(text: str) -> str:
    """Keys, tokens and passwords never leave the laptop as text."""
    return guard.clean(text)


def terminal_text(hwnd: int, lines: int = 40) -> str:
    """What a terminal window shows now (its text pattern), last lines, secrets hidden; "" when it can't be read."""
    from uiautomation import uiautomation as ua

    u, _cache, _cond = _uia()
    core = ua._AutomationClient.instance().UIAutomationCore
    root = u.ElementFromHandle(hwnd)
    found = root.FindAll(7, u.CreatePropertyCondition(30040, True))  # IsTextPatternAvailable
    best = ""
    for i in range(min(found.Length, 6)):
        try:
            pat = found.GetElement(i).GetCurrentPattern(10014).QueryInterface(core.IUIAutomationTextPattern)
            seen = pat.GetVisibleRanges()
            text = "\n".join(seen.GetElement(k).GetText(12000) for k in range(min(seen.Length, 200)))
        except Exception:  # noqa: BLE001
            continue
        if len(text) > len(best):
            best = text
    rows = [ln.rstrip()[:160] for ln in best.replace("\r", "\n").splitlines() if ln.strip()]
    return redact("\n".join(rows[-lines:]))


def terminal_kind(title: str, text: str) -> str:
    """Which program runs in a terminal window, from what it shows."""
    t = f"{title}\n{text}"
    if re.search(r"claude code|welcome to claude|\? for shortcuts|bypass permissions|esc to interrupt|⏵⏵|✻|✳", t, re.I):
        return "Claude Code (a CLI in a terminal)"
    if re.search(r"openai codex|codex cli|\bcodex\b.*(model|approval)", t, re.I):
        return "Codex CLI (in a terminal)"
    if re.search(r"gemini cli|type your message or @path", t, re.I):
        return "Gemini CLI (in a terminal)"
    if re.search(r"^PS [A-Z]:\\", text, re.M) or "powershell" in title.lower():
        return "PowerShell"
    if re.search(r"^[A-Z]:\\[^>\n]*>", text, re.M):
        return "Command Prompt"
    if re.search(r"^\S+@\S+[:~].*[$#]", text, re.M):
        return "a Linux or Git Bash shell"
    return "a terminal"


def terminal_state(kind: str, text: str) -> str:
    """Busy, waiting for an answer, or idle: from the last lines only."""
    tail = "\n".join(text.splitlines()[-12:])
    if re.search(r"esc to interrupt|thinking|running…", tail, re.I):
        return "working now"
    if re.search(r"do you want|\(y/n\)|\[y/n\]|yes, and don't ask|❯ 1\.|press enter to", tail, re.I):
        return "waiting for his answer"
    if re.search(r"(^PS [A-Z]:\\.*>|^[A-Z]:\\.*>|[$#❯>])\s*$", tail, re.M):
        return "idle at its prompt"
    return ""
