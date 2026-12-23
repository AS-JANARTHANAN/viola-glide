"""Text that a program paints itself (video and 3D editors, games, canvases): Windows' accessibility doesn't know it, so it
is read off the window's own picture by Windows' text recognition, offline, in about 0.2 s. Every line gets a number like a
real button, and can be pressed, double-clicked and dragged by it.

ReadImage.exe --serve (engine/tools/ReadImage.cs) stays open next to the bar, so nothing has to start for a step.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCALES = (1.5, 2.0)  # small interface text is read better a little larger; each reading alone skips a word now and then
MOST = 80


class Drawn:
    """Stands in for a Windows element: a name and a place, nothing to call."""

    IsEnabled = True

    def __init__(self, name: str, rect: tuple) -> None:
        import uiautomation as auto

        self.Name, self.BoundingRectangle = name, auto.Rect(*rect)


class _Reader:
    def __init__(self) -> None:
        self.proc, self.lock, self.dead = None, threading.Lock(), False

    def _start(self):
        near = Path(os.getenv("VIOLA_ENGINE") or Path(__file__).parent / "desktop" / "viola.exe").with_name("ReadImage.exe")
        exe = next((p for p in (near, Path(__file__).with_name("ReadImage.exe")) if p.is_file()), None)
        if exe is None:
            self.dead = True
            return None
        self.proc = subprocess.Popen([str(exe), "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return self.proc

    def words(self, img, timeout: float = 3.0, what: str = "") -> list[tuple]:
        """[(line number, left, top, width, height, word)] in the picture's own pixels; what="faces": where faces are."""
        with self.lock:
            p = self.proc if self.proc and self.proc.poll() is None else None if self.dead else self._start()
            if p is None:
                return []
            stop = threading.Timer(timeout, p.kill)  # a stuck reader must not hold up a step: it is started again next time
            stop.start()
            try:
                p.stdin.write(f"{img.width} {img.height}{' ' + what if what else ''}\n".encode() + img.convert("RGBA").tobytes("raw", "BGRA"))
                p.stdin.flush()
                out = []
                while line := p.stdout.readline().decode("utf-8", "replace").rstrip("\r\n"):
                    a = line.split("\t")
                    out.append((*map(int, a[:5]), a[5]))
                return out
            except (OSError, ValueError, IndexError):
                p.kill()
                return []
            finally:
                stop.cancel()


READERS = tuple(_Reader() for _ in SCALES)  # side by side: two readings take as long as the slower one
_ARROW = re.compile(r"^(?:[>v<^•·○●□■▶▼+x]|\W+)$")


def pieces(words: list[tuple]) -> list[tuple]:
    """Words -> (text, (left, top, right, bottom)): a line is cut where the gap is too wide for one label."""
    rows: list[list] = []
    for w in words:
        last = rows[-1][-1] if rows else None
        if last and last[0] == w[0] and 0 <= w[1] - (last[1] + last[3]) + 2 < max(last[4], w[4]) * 0.75 + 2:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for row in rows:
        while len(row) > 1 and _ARROW.match(row[0][5]):  # the little arrow before a tree item
            row = row[1:]
        text = " ".join(w[5] for w in row)
        if len(re.findall(r"[^\W\d]", text)) >= 2 or len(re.findall(r"\d", text)) >= 3:
            out.append((text, (min(w[1] for w in row), min(w[2] for w in row), max(w[1] + w[3] for w in row), max(w[2] + w[4] for w in row))))
    return out


def face(img) -> tuple | None:
    """Where the biggest face in a picture is (left, top, right, bottom), found on this PC by Windows itself. None without one."""
    from PIL import Image, ImageOps

    k = max(1.0, min(3.0, 900 / max(1, img.width)))
    big = img.convert("L").resize((round(img.width * k), round(img.height * k)), Image.BICUBIC)
    for look in (big, ImageOps.autocontrast(big, cutoff=1), ImageOps.equalize(big)):  # dark and grey log footage hides a face
        if found := READERS[0].words(look, what="faces"):
            _n, x, y, w, h, _t = max(found, key=lambda f: f[3] * f[4])
            return x / k, y / k, (x + w) / k, (y + h) / k
    return None


def clip_numbers(img) -> dict:
    """The little numbers over a row of evenly spaced thumbnails (01 02 03 ...): {number: x of its middle in the picture}."""
    from PIL import Image

    img, seen = img.convert("RGB"), {}
    for k in (2, 4):  # one size misses a number the other one reads
        big = Image.new("RGB", (img.width * k, img.height * k + 40), img.getpixel((img.width - 3, 3)))
        big.paste(img.resize((img.width * k, img.height * k), Image.BICUBIC), (0, 20))
        for _n, x, _y, w, _h, t in READERS[0].words(big):
            if re.fullmatch(r"\d{2,3}", t):
                seen.setdefault(int(t), (x + w / 2) / k)
    steps = sorted((x2 - x1) / (b - a) for (a, x1), (b, x2) in zip(sorted(seen.items()), sorted(seen.items())[1:]))
    if not steps:
        return {n: round(x) for n, x in seen.items()}
    step = steps[len(steps) // 2]  # they stand evenly: a misread number doesn't fit, a missed one is filled in
    base = sorted(x - n * step for n, x in seen.items())[len(seen) // 2]
    right = [n for n, x in seen.items() if abs(base + n * step - x) < step / 4]
    return {n: round(base + n * step) for n in range(min(right), max(right) + 1)} if right else {}


def read(img, left: int, top: int) -> list[tuple]:
    """The text in a picture whose corner is at left, top on the desktop: [(text, desktop rectangle)]."""
    from PIL import Image

    def one(reader: _Reader, scale: float) -> list[tuple]:
        big = img if img.width * scale > 5000 else img.resize((round(img.width * scale), round(img.height * scale)), Image.BICUBIC)
        k = big.width / max(1, img.width)
        return [(text, (left + round(r[0] / k), top + round(r[1] / k), left + round(r[2] / k), top + round(r[3] / k)))
                for text, r in pieces(reader.words(big))]

    with ThreadPoolExecutor(len(SCALES)) as pool:
        first, *more = pool.map(one, READERS, SCALES)
    for found in more:
        first = merge(first, found)
    return first


def merge(first: list[tuple], second: list[tuple]) -> list[tuple]:
    """Both readings: what only one saw is added; of the same text the more complete one stays ("Text+" over "Text")."""
    out = list(first)
    for text, r in second:
        x, y = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        hit = [i for i, (_t, b) in enumerate(out) if b[0] - 3 <= x <= b[2] + 3 and b[1] - 3 <= y <= b[3] + 3
               or r[0] - 3 <= (b[0] + b[2]) / 2 <= r[2] + 3 and r[1] - 3 <= (b[1] + b[3]) / 2 <= r[3] + 3]
        if not hit:
            out.append((text, r))
        elif len(hit) == 1 and len(text) > len(out[hit[0]][0]) and text.startswith(out[hit[0]][0]):
            out[hit[0]] = (text, r)
    return out


def where(box: tuple, area: tuple) -> str:
    """Which part of the window: tells two painted texts of the same name apart."""
    x = ((box[0] + box[2]) / 2 - area[0]) / max(1, area[2] - area[0])
    y = ((box[1] + box[3]) / 2 - area[1]) / max(1, area[3] - area[1])
    return f"{'top' if y < 0.33 else 'middle' if y < 0.67 else 'bottom'} {'left' if x < 0.33 else 'middle' if x < 0.67 else 'right'}"


def warm() -> None:
    from PIL import Image

    for reader in READERS:
        reader.words(Image.new("RGB", (64, 32)))


def missing(found: list[tuple], rects: dict, labels: dict, area: tuple) -> list[tuple]:
    """Only what has no number yet, inside the window."""
    plain = lambda s: re.sub(r"\W+", "", s.lower())  # noqa: E731
    out = []
    for text, r in found:
        x, y = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
        if not (area[0] <= x < area[2] and area[1] <= y < area[3]):
            continue
        me = plain(text)
        if any(b[0] - 4 <= x <= b[2] + 4 and b[1] - 4 <= y <= b[3] + 4 and (me in plain(labels.get(n, "")) or plain(labels.get(n, "")) and plain(labels[n]) in me)
               for n, b in rects.items()):
            continue
        out.append((text, r))
    return out[:MOST]
