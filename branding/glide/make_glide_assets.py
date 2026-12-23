"""Draw every Glide logo file from glide_paths.json (traced once from the logo artwork).

    python make_glide_assets.py            # writes the files next to this script
    python make_glide_assets.py --install  # and copies them where the apps load them from

Glide is the name of Viola's screen-control feature (she sees and works on the laptop or phone screen until the
user stops her). The mark: two swooshes rising from bottom left to top right; the upper one violet fading to lilac at
its tip, the lower one a deeper violet.

Files (all transparent, the mark centred in a square):
  glide.svg                light backgrounds (the Viola window, the phone pill's white sheet)
  glide_on_dark.svg        dark glass (the takeover bar): both swooshes lifted so they read on #1E1933
  glide_{24,64,256}.png    and glide_on_dark_{24,64,256}.png
  glide.ico                16, 24, 32, 48, 64, 128, 256
  glide_on_dark_96.rgba    96 x 96 straight RGBA for the engine's bar (overlay/mod.rs premultiplies it itself)

The SVGs are the masters for anything new (a store listing, a website); the apps load the PNG / RGBA copies.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
VIOLA = HERE.parent.parent
PATHS = json.loads((HERE / "glide_paths.json").read_text())

# Colours as traced from the source (light), and lifted for dark glass. Upper: bottom-left tip -> top-right tip.
LIGHT = {"upper": ("#7C32FA", "#D09AFA"), "lower": ("#6A29FA", "#8B30FD")}
DARK = {"upper": ("#9A63FF", "#E6CCFF"), "lower": ("#8B5CFF", "#B07CFF")}
GLASS = (30, 25, 51)  # the bar's dark glass, #1E1933
PAD = 0.07  # room around the mark in its square, as a share of the side


def hex_rgb(h: str) -> tuple[int, int, int]:
    return tuple(int(h[i : i + 2], 16) for i in (1, 3, 5))


def lum(rgb) -> float:
    def ch(v):
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def flatten(segments, steps=48) -> np.ndarray:
    pts = []
    t = np.linspace(0, 1, steps)[:, None]
    for s in segments:
        c = np.array(s)
        q = (1 - t) ** 3 * c[0] + 3 * (1 - t) ** 2 * t * c[1] + 3 * (1 - t) * t**2 * c[2] + t**3 * c[3]
        pts.extend(q[:-1].tolist())
    return np.array(pts)


def frame():
    """The square (x0, y0, side) in source pixels that holds the whole mark with PAD around it."""
    allp = np.vstack([flatten(s["segments"]) for s in PATHS["shapes"]])
    lo, hi = allp.min(0), allp.max(0)
    side = (hi - lo).max() / (1 - 2 * PAD)
    mid = (lo + hi) / 2
    return mid[0] - side / 2, mid[1] - side / 2, side


def grad_ends(shape) -> tuple[np.ndarray, np.ndarray]:
    """Gradient end points along the traced colour direction, placed level with the two tips."""
    t0, t1 = (np.array(p) for p in shape["tips"])
    g = np.array(shape["gradient_dir"])
    mid = (t0 + t1) / 2
    return mid + g * ((t0 - mid) @ g), mid + g * ((t1 - mid) @ g)


def names(i: int) -> str:
    return "upper" if i == 0 else "lower"


# --- SVG --------------------------------------------------------------------------------------------------


def svg(colours: dict) -> str:
    x0, y0, side = frame()
    k = 256 / side

    def P(p):
        return f"{(p[0] - x0) * k:.2f} {(p[1] - y0) * k:.2f}"

    defs, paths = [], []
    for i, s in enumerate(PATHS["shapes"]):
        n = names(i)
        a, b = grad_ends(s)
        c0, c1 = colours[n]
        defs.append(
            f'    <linearGradient id="glide-{n}" gradientUnits="userSpaceOnUse" '
            f'x1="{(a[0] - x0) * k:.2f}" y1="{(a[1] - y0) * k:.2f}" x2="{(b[0] - x0) * k:.2f}" y2="{(b[1] - y0) * k:.2f}">\n'
            f'      <stop offset="0" stop-color="{c0}"/>\n      <stop offset="1" stop-color="{c1}"/>\n'
            f"    </linearGradient>"
        )
        segs = s["segments"]
        d = f"M{P(segs[0][0])}" + "".join(f" C{P(c[1])} {P(c[2])} {P(c[3])}" for c in segs) + " Z"
        paths.append(f'  <path fill="url(#glide-{n})" d="{d}"/>')
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">\n'
        "  <title>Glide</title>\n  <defs>\n" + "\n".join(defs) + "\n  </defs>\n" + "\n".join(paths) + "\n</svg>\n"
    )


# --- Raster -----------------------------------------------------------------------------------------------


def render(size: int, colours: dict, ss: int = 8) -> Image.Image:
    """The mark at size x size, straight RGBA, drawn at ss times the size and averaged down (premultiplied)."""
    x0, y0, side = frame()
    big = size * ss
    k = big / side
    yy, xx = np.mgrid[0:big, 0:big].astype(float)
    sx = (xx + 0.5) / k + x0  # source coordinates of each big pixel
    sy = (yy + 0.5) / k + y0
    acc = np.zeros((big, big, 4))
    for i, s in enumerate(PATHS["shapes"]):
        n = names(i)
        poly = (flatten(s["segments"]) - [x0, y0]) * k
        m = Image.new("L", (big, big), 0)
        ImageDraw.Draw(m).polygon([tuple(p) for p in poly], fill=255)
        cov = np.asarray(m, float) / 255
        a, b = grad_ends(s)
        g = b - a
        t = np.clip(((sx - a[0]) * g[0] + (sy - a[1]) * g[1]) / (g @ g), 0, 1)[..., None]
        c0, c1 = (np.array(hex_rgb(c), float) for c in colours[n])
        rgb = c0 + (c1 - c0) * t
        acc[..., :3] = rgb * cov[..., None] + acc[..., :3] * (1 - cov[..., None])  # premultiplied over
        acc[..., 3] = cov + acc[..., 3] * (1 - cov)
    small = acc.reshape(size, ss, size, ss, 4).mean((1, 3))
    a = small[..., 3:4]
    rgb = np.where(a > 1e-6, small[..., :3] / np.maximum(a, 1e-6), 0)
    out = np.concatenate([rgb, a * 255], -1).round().clip(0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def write_all() -> list[Path]:
    made = []
    for name, cols in (("glide", LIGHT), ("glide_on_dark", DARK)):
        p = HERE / f"{name}.svg"
        p.write_text(svg(cols), encoding="utf-8")
        made.append(p)
        for size in (24, 64, 256):
            p = HERE / f"{name}_{size}.png"
            render(size, cols).save(p, optimize=True)
            made.append(p)
    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    big = render(256, LIGHT)
    p = HERE / "glide.ico"
    big.save(p, sizes=[(s, s) for s in ico_sizes], append_images=[render(s, LIGHT) for s in ico_sizes[:-1]])
    made.append(p)
    p = HERE / "glide_on_dark_96.rgba"
    p.write_bytes(render(96, DARK).tobytes())
    made.append(p)
    return made


# Where each app loads its assets from. Both the window (dark, 22 Dec) and the takeover bar (dark glass) use the
# on-dark mark: Build.ps1 embeds engine/assets/glide_on_dark_64.png in ViolaDesktop.exe, overlay/mod.rs embeds the .rgba.
# The phone: its pill is a light sheet (glide-mark.png), the app itself is dark (glide-mark-dark.png); the Android
# pill reads them through flutter_assets, so they live in app/assets and are listed in pubspec.yaml.
INSTALL = {
    "glide_on_dark_96.rgba": [VIOLA / "engine" / "assets" / "glide_on_dark_96.rgba"],
    "glide_on_dark_64.png": [VIOLA / "engine" / "assets" / "glide_on_dark_64.png"],
    "glide_256.png": [VIOLA / "app" / "assets" / "glide-mark.png"],
    "glide_on_dark_256.png": [VIOLA / "app" / "assets" / "glide-mark-dark.png"],
}


def install() -> None:
    for name, dests in INSTALL.items():
        for d in dests:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / name, d)
            print("  ->", d.relative_to(VIOLA))


if __name__ == "__main__":
    for n, cols in (("light", LIGHT), ("on dark", DARK)):
        for part, (c0, c1) in cols.items():
            print(f"{n:8} {part}: {c0} {contrast(hex_rgb(c0), GLASS):.1f}:1 / {c1} {contrast(hex_rgb(c1), GLASS):.1f}:1 on glass,"
                  f" {contrast(hex_rgb(c0), (255, 255, 255)):.1f}:1 / {contrast(hex_rgb(c1), (255, 255, 255)):.1f}:1 on white")
    for p in write_all():
        print("wrote", p.name)
    if "--install" in sys.argv:
        install()
