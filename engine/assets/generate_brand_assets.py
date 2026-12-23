"""Generate cleaned, cropped, and scaled Viola brand assets from ../brand-input/*.png.

Run from Viola-Source/:
    python assets/generate_brand_assets.py

All PNG outputs are straight (unpremultiplied) RGBA.
All .rgba outputs for Win32 UpdateLayeredWindow are premultiplied RGBA,
premultiplied exactly once in float64 before downsampling.
"""

from __future__ import annotations

import glob
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
BRAND_IN = ROOT.parent / "brand-input"
ASSETS = ROOT / "assets"
ICONS_DIR = ASSETS / "icons"
CALLS_ASSETS = ROOT / "integrations" / "calls" / "assets"
CALLS_ICONS = CALLS_ASSETS / "icons"

ICON_GRID = [
    ["mic", "camera", "monitor"],
    ["globe", "folder", "code"],
    ["phone", "search", "sparkles"],
]


def find_input(pattern: str) -> Path:
    matches = sorted(BRAND_IN.glob(pattern))
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected 1 match for {pattern} in {BRAND_IN}, found {matches}")
    return matches[0]


def clean_alpha_mask(rgba: np.ndarray, core_thresh: int = 32, edge_thresh: int = 4) -> np.ndarray:
    """Keep only pixels connected (8-way) to core opaque pixels, removing isolated haze."""
    a = rgba[:, :, 3]
    allowed = a >= edge_thresh
    keep = a >= core_thresh
    for _ in range(48):
        dil = keep.copy()
        dil[1:, :] |= keep[:-1, :]
        dil[:-1, :] |= keep[1:, :]
        dil[:, 1:] |= keep[:, :-1]
        dil[:, :-1] |= keep[:, 1:]
        dil[1:, 1:] |= keep[:-1, :-1]
        dil[1:, :-1] |= keep[:-1, 1:]
        dil[:-1, 1:] |= keep[1:, :-1]
        dil[:-1, :-1] |= keep[1:, 1:]
        nxt = dil & allowed
        if np.array_equal(nxt, keep):
            break
        keep = nxt
    out = rgba.copy()
    out[~keep] = 0
    return out


def tight_bbox(rgba: np.ndarray, thresh: int = 1) -> tuple[int, int, int, int]:
    ys, xs = np.where(rgba[:, :, 3] >= thresh)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def pad_square_straight(img: Image.Image, target_size: int, margin_frac: float = 0.06) -> Image.Image:
    """Resize straight-RGBA image using premultiplied resampling to avoid color fringe, then unpremultiply."""
    arr = np.array(img.convert("RGBA"), dtype=np.float64)
    h, w = arr.shape[:2]
    side = max(h, w)
    pad = int(round(side * margin_frac))
    canvas_side = side + 2 * pad
    canvas = np.zeros((canvas_side, canvas_side, 4), dtype=np.float64)
    ox = (canvas_side - w) // 2
    oy = (canvas_side - h) // 2
    canvas[oy : oy + h, ox : ox + w] = arr

    pre = to_premultiplied(canvas)
    resized_pre = resample_premultiplied(pre, target_size, target_size)
    straight = to_straight(resized_pre)
    return Image.fromarray(np.clip(np.round(straight), 0, 255).astype(np.uint8), "RGBA")


def to_premultiplied(straight_rgba: np.ndarray) -> np.ndarray:
    out = straight_rgba.astype(np.float64).copy()
    a = out[:, :, 3:4] / 255.0
    out[:, :, :3] *= a
    return out


def to_straight(pre_rgba: np.ndarray) -> np.ndarray:
    out = np.zeros_like(pre_rgba, dtype=np.float64)
    a = pre_rgba[:, :, 3]
    out[:, :, 3] = a
    nz = a > 0.5
    out[nz, :3] = np.clip(pre_rgba[nz, :3] * (255.0 / a[nz, None]), 0.0, 255.0)
    return out


def resample_premultiplied(pre_rgba: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Box/area + Lanczos high-quality premultiplied resize without unpremultiplied bleed."""
    chans = []
    for c in range(4):
        band = Image.fromarray(pre_rgba[:, :, c].astype(np.float32), mode="F")
        resized = band.resize((new_w, new_h), resample=Image.Resampling.LANCZOS)
        chans.append(np.array(resized, dtype=np.float64))
    out = np.stack(chans, axis=-1)
    out = np.clip(out, 0.0, 255.0)
    # Enforce premultiplied invariant: rgb <= alpha
    out[:, :, :3] = np.minimum(out[:, :, :3], out[:, :, 3:4])
    return out


def premult_rgba_bytes(img: Image.Image, size: int) -> bytes:
    """Convert straight-RGBA image to exact size premultiplied RGBA bytes (premultiplied once)."""
    arr = np.array(img.convert("RGBA"), dtype=np.float64)
    pre = to_premultiplied(arr)
    if arr.shape[0] != size or arr.shape[1] != size:
        pre = resample_premultiplied(pre, size, size)
    u8 = np.clip(np.round(pre), 0, 255).astype(np.uint8)
    # Strict invariant check
    for c in range(3):
        u8[:, :, c] = np.minimum(u8[:, :, c], u8[:, :, 3])
    return u8.tobytes()


def save_ico_with_badge(base_256: Image.Image, out_path: Path, badge_rgb: tuple[int, int, int] | None) -> None:
    sizes = [16, 24, 32, 48, 64, 256]
    frames = []
    for sz in sizes:
        im = pad_square_straight(base_256, sz, margin_frac=0.04)
        if badge_rgb is not None:
            draw = ImageDraw.Draw(im)
            r = max(2, int(round(sz * 0.20)))
            cx = sz - r - max(1, sz // 16)
            cy = sz - r - max(1, sz // 16)
            # Crisp dark/white outer ring + status fill
            draw.ellipse((cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1), fill=(255, 255, 255, 245))
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*badge_rgb, 255))
        frames.append(im)
    frames[-1].save(out_path, format="ICO", sizes=[(s, s) for s in sizes], append_images=frames[:-1])


def bands_1d(proj: np.ndarray, min_count: int = 10) -> list[tuple[int, int]]:
    res = []
    in_band = False
    start = 0
    for i, v in enumerate(proj):
        if v > min_count and not in_band:
            in_band = True
            start = i
        elif v <= min_count and in_band:
            in_band = False
            res.append((start, i))
    if in_band:
        res.append((start, len(proj)))
    return res


def build_logo() -> Image.Image:
    p = find_input("*logo*.png")
    raw = np.array(Image.open(p).convert("RGBA"))
    cleaned = clean_alpha_mask(raw)
    x0, y0, x1, y1 = tight_bbox(cleaned)
    cropped = Image.fromarray(cleaned[y0:y1, x0:x1], "RGBA")
    cropped.save(ASSETS / "viola_mark.png")
    for sz in [256, 128, 64, 48, 32, 16]:
        pad_square_straight(cropped, sz, margin_frac=0.06).save(ASSETS / f"viola_mark_{sz}.png")
    # Overlay bar 40x40 premultiplied RGBA
    m40 = pad_square_straight(cropped, 40, margin_frac=0.05)
    (ASSETS / "viola_mark_40.rgba").write_bytes(premult_rgba_bytes(m40, 40))

    # Multi-size icons for executable & tray states
    save_ico_with_badge(cropped, ASSETS / "viola.ico", None)
    save_ico_with_badge(cropped, ASSETS / "viola_tray_idle.ico", None)
    save_ico_with_badge(cropped, ASSETS / "viola_tray_silent.ico", (43, 159, 217))   # Cyan tracking
    save_ico_with_badge(cropped, ASSETS / "viola_tray_listen.ico", (123, 82, 234))   # Violet listening
    save_ico_with_badge(cropped, ASSETS / "viola_tray_work.ico", (95, 53, 229))      # Indigo working

    # Calls assets
    pad_square_straight(cropped, 256, margin_frac=0.06).save(CALLS_ASSETS / "viola-mark.png")

    # viola-orb.png (480x480 radial background + authentic mark)
    w, h = 480, 480
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    dx = (xx / w - 0.55) / 0.87
    dy = (yy / h - 0.34) / 0.60
    dist = np.clip(np.sqrt(dx * dx + dy * dy), 0.0, 1.0)
    c0 = np.array([73.0, 45.0, 138.0])
    c1 = np.array([13.0, 9.0, 31.0])
    bg = np.zeros((h, w, 4), dtype=np.uint8)
    bg[:, :, :3] = np.clip(np.round(c0 * (1.0 - dist[:, :, None]) + c1 * dist[:, :, None]), 0, 255).astype(np.uint8)
    bg[:, :, 3] = 255
    orb_bg = Image.fromarray(bg, "RGBA")
    mark_orb = pad_square_straight(cropped, 340, margin_frac=0.04)
    orb_bg.alpha_composite(mark_orb, ((w - 340) // 2, (h - 340) // 2))
    orb_bg.convert("RGB").save(CALLS_ASSETS / "viola-orb.png")

    # viola-ring.png (900x1920 incoming Android background with soft violet-cyan ambient bloom)
    rw, rh = 900, 1920
    ry, rx = np.mgrid[0:rh, 0:rw].astype(np.float64)
    # Two soft gaussian blooms matching left violet (#7B52EA) and right cyan (#7DCAFB)
    g1 = np.exp(-(((rx / rw - 0.30) ** 2) / 0.16 + ((ry / rh - 0.36) ** 2) / 0.09))
    g2 = np.exp(-(((rx / rw - 0.74) ** 2) / 0.18 + ((ry / rh - 0.44) ** 2) / 0.10))
    base = np.array([13.0, 9.0, 31.0])
    v_glow = np.array([98.0, 62.0, 200.0])
    c_glow = np.array([62.0, 155.0, 224.0])
    ring = np.clip(base + v_glow * (0.48 * g1[:, :, None]) + c_glow * (0.30 * g2[:, :, None]), 0, 255).astype(np.uint8)
    ring_img = Image.fromarray(ring, "RGB")
    # Faint centered watermark of the authentic mark behind CallKit UI
    wm = pad_square_straight(cropped, 540, margin_frac=0.05)
    wm_arr = np.array(wm, dtype=np.float64)
    wm_arr[:, :, 3] *= 0.22
    ring_rgba = ring_img.convert("RGBA")
    ring_rgba.alpha_composite(Image.fromarray(wm_arr.astype(np.uint8), "RGBA"), ((rw - 540) // 2, 340))
    ring_rgba.convert("RGB").save(CALLS_ASSETS / "viola-ring.png")

    print(f"Logo built: {cropped.size}, assets written to {ASSETS}")
    return cropped


def build_icons() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    CALLS_ICONS.mkdir(parents=True, exist_ok=True)
    p = find_input("*icon family*.png")
    raw = np.array(Image.open(p).convert("RGBA"))
    cleaned = clean_alpha_mask(raw)
    a = cleaned[:, :, 3]
    row_bands = bands_1d((a >= 16).sum(axis=1))
    col_bands = bands_1d((a >= 16).sum(axis=0))
    if len(row_bands) != 3 or len(col_bands) != 3:
        raise RuntimeError(f"Unexpected 3x3 grid detection: rows={row_bands}, cols={col_bands}")

    for r_idx, (ry0, ry1) in enumerate(row_bands):
        for c_idx, (cx0, cx1) in enumerate(col_bands):
            name = ICON_GRID[r_idx][c_idx]
            cell = cleaned[ry0:ry1, cx0:cx1]
            bx0, by0, bx1, by1 = tight_bbox(cell)
            tile = Image.fromarray(cell[by0:by1, bx0:bx1], "RGBA")
            pad_square_straight(tile, 128, margin_frac=0.06).save(ICONS_DIR / f"{name}.png")
            pad_square_straight(tile, 64, margin_frac=0.06).save(ICONS_DIR / f"{name}_64.png")
            pad_square_straight(tile, 24, margin_frac=0.06).save(ICONS_DIR / f"{name}_24.png")
            i20 = pad_square_straight(tile, 20, margin_frac=0.05)
            (ICONS_DIR / f"{name}_20.rgba").write_bytes(premult_rgba_bytes(i20, 20))
            if name in ("phone", "monitor", "mic", "sparkles"):
                pad_square_straight(tile, 64, margin_frac=0.06).save(CALLS_ICONS / f"{name}_64.png")
    print(f"9 icons exported to {ICONS_DIR}")


def build_cursor() -> None:
    p = find_input("*cursor*.png")
    raw = np.array(Image.open(p).convert("RGBA"))
    cleaned = clean_alpha_mask(raw)
    x0, y0, x1, y1 = tight_bbox(cleaned)
    crop = cleaned[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]

    # Compute exact action tip hotspot after cropping (outer rounded tip arc centroid)
    ca = crop[:, :, 3]
    yy, xx = np.mgrid[0:ch, 0:cw]
    ys_o, xs_o = np.where(ca >= 128)
    min_l1 = int((xs_o + ys_o).min())
    arc_mask = (ca >= 128) & ((xx + yy) <= min_l1 + 2)
    ay, ax = np.where(arc_mask)
    tip_x = float(ax.mean())
    tip_y = float(ay.mean())

    # Save cleaned cropped master PNG (straight RGBA)
    Image.fromarray(crop, "RGBA").save(ASSETS / "viola_cursor.png")

    # Place cropped cursor at (0, 0) inside a square canvas of side max(cw, ch)
    # so hotspot coordinates scale cleanly without extra offset shift.
    side = max(cw, ch)
    square = np.zeros((side, side, 4), dtype=np.float64)
    square[:ch, :cw] = crop.astype(np.float64)

    # Premultiply EXACTLY ONCE in float64, resample to 128x128 in premultiplied space
    pre = to_premultiplied(square)
    pre_128 = resample_premultiplied(pre, 128, 128)
    u8_128 = np.clip(np.round(pre_128), 0, 255).astype(np.uint8)
    for c in range(3):
        u8_128[:, :, c] = np.minimum(u8_128[:, :, c], u8_128[:, :, 3])

    # Verify premultiplication invariant
    assert np.all(u8_128[:, :, 0] <= u8_128[:, :, 3])
    assert np.all(u8_128[:, :, 1] <= u8_128[:, :, 3])
    assert np.all(u8_128[:, :, 2] <= u8_128[:, :, 3])

    (ASSETS / "viola_cursor_128.rgba").write_bytes(u8_128.tobytes())

    scale = 128.0 / side
    master_tip_x = tip_x * scale
    master_tip_y = tip_y * scale
    meta = {
        "cropped_width": cw,
        "cropped_height": ch,
        "square_side": side,
        "cropped_tip_x": round(tip_x, 3),
        "cropped_tip_y": round(tip_y, 3),
        "master_size": 128,
        "master_tip_x": round(master_tip_x, 3),
        "master_tip_y": round(master_tip_y, 3),
    }
    (ASSETS / "cursor_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Cursor built: cropped {cw}x{ch}, master tip=({master_tip_x:.3f}, {master_tip_y:.3f})")


if __name__ == "__main__":
    ASSETS.mkdir(parents=True, exist_ok=True)
    CALLS_ASSETS.mkdir(parents=True, exist_ok=True)
    build_logo()
    build_icons()
    build_cursor()
