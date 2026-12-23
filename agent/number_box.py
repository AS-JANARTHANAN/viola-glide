"""The number boxes of editors made with Qt (DaVinci Resolve's Gamma, Temp, Softness, Zoom ...).

To Windows such a box is only a small text "0.00" in a nameless frame. A double click turns it into a field, Enter puts the
new number in. Here the box gets its name (the words beside it, or its maker's id) and its number, so an exact value is one
step instead of a drag on a tiny wheel, and what it holds afterwards is read back.
"""
from __future__ import annotations

import ast
import re
import time

from PIL import ImageChops

NUMBER = re.compile(r"-?\d{1,6}(?:\.\d{1,4})?")
_MAKER = re.compile(r"(?:Invisible|Label|Slider|Spin|Box|Edit|Value|Widget|Numeric|Field|Double)+\d*$")


def name_of(beside: str, automation_id: str) -> str:
    """"Color Boost" from the words beside the box, else "Gamma Y" from "main.gammaYLabelSlider"."""
    if any(c.isalpha() for c in beside):
        return beside.strip(" :")[:40]
    last = _MAKER.sub("", re.split(r"[.:/\\#]", automation_id or "")[-1])
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[_\-]+", " ", re.sub(r"^m_|^_+|^[hv]?[sS]lider(?=[A-Z])", "", last)).split()
    return " ".join(w[:1].upper() + w[1:] for w in words)[:40]


_SUM = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


def wanted(value: str, now: float | None) -> float | None:
    """The number meant: "0.05", "+=0.05" (that much more than now) or a small sum "50+(0.42-0.5)*23.4". None when it is none."""
    said = str(value).strip().rstrip("%").strip()
    more = re.match(r"([+-])=", said)
    if more and now is None:
        return None

    def work(x) -> float:
        if isinstance(x, ast.Constant) and type(x.value) in (int, float):
            return float(x.value)
        if isinstance(x, ast.BinOp) and type(x.op) in _SUM:
            return _SUM[type(x.op)](work(x.left), work(x.right))
        if isinstance(x, ast.UnaryOp) and isinstance(x.op, (ast.USub, ast.UAdd)):
            return -work(x.operand) if isinstance(x.op, ast.USub) else work(x.operand)
        raise ValueError(said)
    said = said[2:] if more else said
    if re.fullmatch(r"-?\d+,\d+", said):
        said = said.replace(",", ".")
    try:
        got = work(ast.parse(said[:80], mode="eval").body)
    except (SyntaxError, ValueError, ZeroDivisionError, RecursionError):
        return None
    got = got if not more else now + got if more[1] == "+" else now - got
    return round(got, 3) if abs(got) < 1e6 else None


# Boxes that place something on the video picture: how far they go for one whole width or height of it, from 50 in the middle
PLACE = {"resolve.exe": (("Pan", 23.4, 1), ("Tilt", 13.2, -1))}


# The panel a box lives in, by that panel's button: opened when the box isn't in sight
PANEL = {"resolve.exe": ((re.compile(r"(?:lift|gamma|gain|offset) [yrgb]|temp|tint|contrast|pivot|mid detail|color boost|shadows|highlights|saturation|hue|lum mix"),
                          "~Color Wheels"),
                         (re.compile(r"size|aspect|pan|tilt|rotate|opacity|soft [1-4]"), "~Window"))}


def panel_of(exe: str, box: str) -> str:
    """The button that shows the panel with this box ("gain y" -> "~Color Wheels"), "" when it isn't known."""
    return next((button for names, button in PANEL.get(exe, ()) if names.fullmatch(box)), "")


def colourful(img) -> bool:
    """Is there real colour in it, not only greys?"""
    return any(max(p) - min(p) > 70 for p in img.convert("RGB").getdata())


def outlined(img, least: int = 60) -> tuple | None:
    """The middle of the node with the red outline (the selected one) in a picture of the node graph. None without one."""
    r, g, b = img.convert("RGB").split()
    red = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 * (v > 170)), g.point(lambda v: 255 * (v < 110))), b.point(lambda v: 255 * (v < 100)))
    w, raw, line, rows = img.width, red.tobytes(), b"\xff" * least, []
    for y in range(img.height):  # only its long straight edges count, not something red in the little picture
        if (x := raw[y * w:(y + 1) * w].find(line)) >= 0:
            end = x
            while end < w and raw[y * w + end]:
                end += 1
            rows.append((y, x, end))
    if not rows or not 30 <= rows[-1][0] - rows[0][0] <= 160:
        return None
    return (rows[0][1] + rows[0][2]) // 2, (rows[0][0] + rows[-1][0]) // 2


def video_part(img, box: tuple) -> tuple:
    """Where the video picture is inside its viewer: the even bars beside or above it are not part of it. img: the viewer alone."""
    small = img.convert("RGB")
    small = small.crop((3, 3, small.width - 3, small.height - 3))  # without the viewer's own thin border
    w, h = small.size
    bar = small.getpixel((1, h // 2)), small.getpixel((w // 2, 1))

    def gap(size: int, line, colour: tuple) -> int:
        for i in range(size // 2 - 4):
            lo_hi = line(i).getextrema()
            if any(hi - lo > 6 or abs(lo - c) > 6 for (lo, hi), c in zip(lo_hi, colour)):
                return i
        return 0
    x = min(gap(w, lambda i: small.crop((i, 0, i + 1, h)), bar[0]), gap(w, lambda i: small.crop((w - 1 - i, 0, w - i, h)), bar[0]))
    y = min(gap(h, lambda i: small.crop((x, i, w - x, i + 1)), bar[1]), gap(h, lambda i: small.crop((x, h - 1 - i, w - x, h - i)), bar[1]))
    x, y = x + 3 if x else 0, y + 3 if y else 0
    return box[0] + x, box[1] + y, box[2] - x, box[3] - y


def skin(video_img, face: tuple) -> dict:
    """How bright a face is in the video picture, in percent of white, as on a waveform: the whole ("") and its left and right side."""
    grey, (x1, y1, x2, y2) = video_img.convert("L"), face
    wide, high = x2 - x1, y2 - y1

    def middle(a: float, b: float) -> float:
        """The middle value: thin lines drawn over the picture (a mask, a watermark) don't count."""
        h = grey.crop((round(x1 + a * wide), round(y1 + 0.25 * high), round(x1 + b * wide), round(y1 + 0.8 * high))).histogram()
        half, seen = sum(h) / 2, 0
        for value, n in enumerate(h):
            seen += n
            if seen >= half:
                return value / 2.55
        return 0.0
    return {"": middle(0.15, 0.85), "left": middle(0.12, 0.46), "right": middle(0.54, 0.88)}


def tones(video_img, viewer: tuple | None = None) -> tuple[float, float]:
    """The darkest and the brightest parts of the video picture, in percent (2 % of it lies outside each). Its edges don't count: bars, captions."""
    if viewer:  # the viewer's bars are not the picture
        x1, y1, x2, y2 = video_part(video_img, viewer)
        video_img = video_img.crop(tuple(round(v) for v in (x1 - viewer[0], y1 - viewer[1], x2 - viewer[0], y2 - viewer[1])))
    w, h = video_img.size
    counts = video_img.convert("L").crop((round(w * 0.08), round(h * 0.16), round(w * 0.92), round(h * 0.8))).histogram()
    most, seen, low, high = sum(counts), 0, None, 100.0
    for value, n in enumerate(counts):
        seen += n
        if low is None and seen >= most * 0.02:
            low = value / 2.55
        if seen >= most * 0.98:
            high = value / 2.55
            break
    return low or 0.0, high


FLAT = 8.5  # percent: log footage has no real black (11 to 17 on Sony S-Log3), a finished picture has (about 4)


def on_face(exe: str, video: tuple, face: tuple, side: str = "") -> dict:
    """The values for a soft circle over a face, or (side "left", "right") over that cheek: a light that reaches past the
    head paints a bright spot on the background."""
    wide, x, y = face[2] - face[0], (face[0] + face[2]) / 2, (face[1] + face[3]) / 2
    share = (face[3] - face[1]) * (0.85 if side else 1.25) / (video[2] - video[0])  # how much of the video's width the circle covers
    x += {"left": -0.16, "right": 0.16}.get(side, 0) * wide
    size = 50 + (share - 0.302) / (0.0238 if share > 0.302 else 0.0068)  # measured on circles of known Size
    return {**place(exe, video, x, y), "Size": round(max(20, min(75, size)), 1), "Soft 1": 8 if side else 6}


def place(exe: str, video: tuple, x: float, y: float) -> dict:
    """The values that put a window (a mask) on the desktop point x, y of the video picture."""
    share = (x - video[0]) / (video[2] - video[0]) - 0.5, (y - video[1]) / (video[3] - video[1]) - 0.5
    return {name: round(50 + s * reach * way, 2) for s, (name, reach, way) in zip(share, PLACE.get(exe, ()))}


class NumberBox:
    """Stands in for a Windows element: the box's name, its place, and the text that shows its number."""

    def __init__(self, name: str, text, enabled: bool = True) -> None:
        self.Name, self.text, self.IsEnabled = name, text, enabled  # text: the uiautomation control that shows the number

    @property
    def BoundingRectangle(self):  # noqa: N802
        return self.text.BoundingRectangle

    def value(self) -> float | None:
        said = (self.text.Name or "").strip()
        return float(said) if NUMBER.fullmatch(said) else None

    def put(self, reader, value: str) -> str | None:
        """Write a number in and check it. None when it is there, else what is wrong."""
        want = wanted(value, self.value())
        if want is None:
            return f"Refused: {self.Name} takes a number."
        digits = len((self.text.Name or "").partition(".")[2]) or 2  # what it shows is rounded like this
        box = self.BoundingRectangle
        if refused := reader._click(box.xcenter(), box.ycenter(), "double"):
            return refused
        auto, end = reader.auto, time.time() + 0.6
        while True:  # the field it turns into
            field = auto.GetFocusedControl()
            at = field.BoundingRectangle if field is not None and field.ControlType == auto.ControlType.EditControl else None
            if at and at.left - 6 <= box.xcenter() <= at.right + 6 and at.top - 6 <= box.ycenter() <= at.bottom + 6:
                break
            if time.time() > end:
                return f"{self.Name} didn't open for typing; nothing was changed."
            time.sleep(0.02)
        auto.SendKeys("{Ctrl}a", waitTime=0.01, interval=0)
        if not reader._send(f"{want:g}"):
            return "Stopped typing: the window in front changed or the user stopped typing."
        auto.SendKeys("{Enter}", waitTime=0.01)
        end = time.time() + 0.5
        while (now := self.value()) is None or abs(now - want) > 0.6 * 10 ** -digits:
            if time.time() > end:
                return f"{self.Name} is {now if now is not None else 'unreadable'} now, not {want:g}: it may not go that far."
            time.sleep(0.03)
        return None
