//! Drawing without a graphics library: glass, lines, discs, light and the marks, into a plain buffer of pixels.
use super::*;

pub(super) fn c_rgb(c: u32) -> [f32; 3] {
    [
        ((c >> 16) & 0xFF) as f32,
        ((c >> 8) & 0xFF) as f32,
        (c & 0xFF) as f32,
    ]
}

/// Signed distance to a rounded box centered in `[0..w, 0..h]`, exact Euclidean corners.
#[inline]
pub(super) fn sd_round_box(px: f32, py: f32, l: f32, t: f32, r: f32, b: f32, rad: f32) -> f32 {
    let cx = (l + r) * 0.5;
    let cy = (t + b) * 0.5;
    let hx = ((r - l) * 0.5 - rad).max(0.0);
    let hy = ((b - t) * 0.5 - rad).max(0.0);
    let dx = (px - cx).abs() - hx;
    let dy = (py - cy).abs() - hy;
    let ox = dx.max(0.0);
    let oy = dy.max(0.0);
    (ox * ox + oy * oy).sqrt() + dx.max(dy).min(0.0) - rad
}

#[inline]
pub(super) fn mix3(a: [f32; 3], b: [f32; 3], t: f32) -> [f32; 3] {
    let t = t.clamp(0.0, 1.0);
    [
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    ]
}

#[inline]
pub(super) fn over_pm(top: [f32; 4], under: [f32; 4]) -> [f32; 4] {
    let k = 1.0 - (top[3] / 255.0).clamp(0.0, 1.0);
    [
        top[0] + under[0] * k,
        top[1] + under[1] * k,
        top[2] + under[2] * k,
        top[3] + under[3] * k,
    ]
}

#[inline]
pub(super) fn premult_pm(c: [f32; 3], a01: f32) -> [f32; 4] {
    let a = (a01.clamp(0.0, 1.0)) * 255.0;
    [c[0] * a / 255.0, c[1] * a / 255.0, c[2] * a / 255.0, a]
}

/// How much of the one outline a pixel has: a crisp line just inside the edge (`d`: distance to it). Everything on glass has exactly
/// this one line; what is focused or listening gets it brighter, never a second one.
#[inline]
pub(super) fn outline(d: f32) -> f32 {
    const LINE: f32 = 1.2;
    (LINE * 0.5 + 0.5 - (d + LINE * 0.5).abs()).clamp(0.0, 1.0)
}

/// Light that fades out evenly from a rounded box, without an edge of its own: listening, the guide box.
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_glow(buf: &mut [[f32; 4]], bw: i32, bh: i32, r: [f32; 4], rad: f32, reach: f32, col: [f32; 3], alpha: f32) {
    if alpha <= 0.002 || reach <= 0.0 {
        return;
    }
    let [l, t, rr, b] = r;
    let rad = rad.min((rr - l) * 0.5).min((b - t) * 0.5).max(0.0);
    for yy in ((t - reach).floor() as i32).max(0)..((b + reach).ceil() as i32).min(bh) {
        for xx in ((l - reach).floor() as i32).max(0)..((rr + reach).ceil() as i32).min(bw) {
            let d = sd_round_box(xx as f32 + 0.5, yy as f32 + 0.5, l, t, rr, b, rad);
            let a = (1.0 - d / reach).clamp(0.0, 1.0).powi(2) * (d + 0.5).clamp(0.0, 1.0) * alpha;
            if a > 0.002 {
                let idx = (yy * bw + xx) as usize;
                buf[idx] = over_pm(premult_pm(col, a), buf[idx]);
            }
        }
    }
}

/// The light glass card everything sits on, with a soft `shadow` inside its `margin` (premultiplied RGBA).
pub(super) fn draw_card(buf: &mut [[f32; 4]], w: i32, h: i32, margin: f32, shadow: f32, radius: f32, edge: Option<[f32; 3]>) {
    let (wf, hf) = (w as f32, h as f32);
    let m = margin.max(1.0);
    let rad = radius.min((wf - 2.0 * m) * 0.5).min((hf - 2.0 * m) * 0.5);
    for yy in 0..h {
        let py = yy as f32 + 0.5;
        let ny = ((py - m) / (hf - 2.0 * m)).clamp(0.0, 1.0);
        for xx in 0..w {
            let px = xx as f32 + 0.5;
            let d = sd_round_box(px, py, m, m, wf - m, hf - m, rad);
            // the shadow lies a little lower than the card
            let ds = sd_round_box(px, py - shadow * 0.22, m, m, wf - m, hf - m, rad).max(0.0);
            let shade = (1.0 - ds / (shadow * 0.78).max(0.5)).clamp(0.0, 1.0).powi(2) * 0.22;
            let mut out = premult_pm([30.0, 22.0, 60.0], shade);
            let cov = (0.5 - d).clamp(0.0, 1.0);
            if cov > 0.001 {
                let col = mix3([253.0, 252.0, 255.0], [243.0, 242.0, 249.0], ny);
                out = over_pm(premult_pm(col, cov * 0.97), out);
                let line = outline(d);
                let (rim, strength) = match edge {
                    Some(c) => (c, 0.85),
                    None => ([206.0, 200.0, 224.0], 0.75),
                };
                out = over_pm(premult_pm(rim, line * strength), out);
            }
            buf[(yy * w + xx) as usize] = out;
        }
    }
}

/// Renders an anti-aliased curvy jelly-glass pill or rounded button into `buf`.
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_jelly_pill(
    buf: &mut [[f32; 4]],
    bw: i32,
    bh: i32,
    l: f32,
    t: f32,
    r: f32,
    b: f32,
    rad: f32,
    top_rgb: [f32; 3],
    bot_rgb: [f32; 3],
    fill_alpha: f32,
    border_rgb: [f32; 3],
    border_alpha: f32,
) {
    let x0 = (l.floor() as i32 - 1).max(0);
    let y0 = (t.floor() as i32 - 1).max(0);
    let x1 = (r.ceil() as i32 + 1).min(bw);
    let y1 = (b.ceil() as i32 + 1).min(bh);
    let h = (b - t).max(1.0);
    for yy in y0..y1 {
        let py = yy as f32 + 0.5;
        let ny = ((py - t) / h).clamp(0.0, 1.0);
        for xx in x0..x1 {
            let px = xx as f32 + 0.5;
            let d = sd_round_box(px, py, l, t, r, b, rad);
            let cov = (0.5 - d).clamp(0.0, 1.0);
            if cov <= 0.001 {
                continue;
            }
            let col = mix3(top_rgb, bot_rgb, ny);
            let idx = (yy * bw + xx) as usize;
            let mut dst = over_pm(premult_pm(col, cov * fill_alpha), buf[idx]);

            let stroke = outline(d) * border_alpha;
            if stroke > 0.001 {
                dst = over_pm(premult_pm(border_rgb, stroke), dst);
            }
            buf[idx] = dst;
        }
    }
}

/// Draws a filled anti-aliased disc into `buf`.
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_disc_aa(
    buf: &mut [[f32; 4]],
    bw: i32,
    bh: i32,
    cx: f32,
    cy: f32,
    r: f32,
    col: [f32; 3],
    alpha: f32,
) {
    let x0 = ((cx - r - 1.5).floor() as i32).max(0);
    let y0 = ((cy - r - 1.5).floor() as i32).max(0);
    let x1 = ((cx + r + 1.5).ceil() as i32).min(bw);
    let y1 = ((cy + r + 1.5).ceil() as i32).min(bh);
    for yy in y0..y1 {
        let dy = yy as f32 + 0.5 - cy;
        for xx in x0..x1 {
            let dx = xx as f32 + 0.5 - cx;
            let d = (dx * dx + dy * dy).sqrt() - r;
            let cov = (0.5 - d).clamp(0.0, 1.0) * alpha;
            if cov > 0.001 {
                let idx = (yy * bw + xx) as usize;
                buf[idx] = over_pm(premult_pm(col, cov), buf[idx]);
            }
        }
    }
}

/// Draws a crisp anti-aliased line segment into `buf`.
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_seg_aa(
    buf: &mut [[f32; 4]],
    bw: i32,
    bh: i32,
    ax: f32,
    ay: f32,
    bx: f32,
    by: f32,
    half_w: f32,
    col: [f32; 3],
    alpha: f32,
) {
    let x0 = ((ax.min(bx) - half_w - 1.5).floor() as i32).max(0);
    let y0 = ((ay.min(by) - half_w - 1.5).floor() as i32).max(0);
    let x1 = ((ax.max(bx) + half_w + 1.5).ceil() as i32).min(bw);
    let y1 = ((ay.max(by) + half_w + 1.5).ceil() as i32).min(bh);
    let vx = bx - ax;
    let vy = by - ay;
    let len2 = vx * vx + vy * vy;
    for yy in y0..y1 {
        let py = yy as f32 + 0.5;
        for xx in x0..x1 {
            let px = xx as f32 + 0.5;
            let t = if len2 > 0.0 {
                (((px - ax) * vx + (py - ay) * vy) / len2).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let dx = px - (ax + t * vx);
            let dy = py - (ay + t * vy);
            let d = (dx * dx + dy * dy).sqrt() - half_w;
            let cov = (0.5 - d).clamp(0.0, 1.0) * alpha;
            if cov > 0.001 {
                let idx = (yy * bw + xx) as usize;
                buf[idx] = over_pm(premult_pm(col, cov), buf[idx]);
            }
        }
    }
}

/// Dark tinted glass (a layered window cannot blur what is behind it): a soft shadow outside, a slightly lighter
/// top, and one thin `rim` line. Drawn over what `buf` holds, at `alpha`.
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_glass(
    buf: &mut [[f32; 4]],
    bw: i32,
    bh: i32,
    r: [f32; 4],
    rad: f32,
    alpha: f32,
    rim: [f32; 3],
    rim_a: f32,
    shadow: f32,
) {
    if alpha <= 0.002 {
        return;
    }
    let [l, t, rr, b] = r;
    let rad = rad.min((rr - l) * 0.5).min((b - t) * 0.5).max(0.0);
    let x0 = ((l - shadow - 1.0).floor() as i32).max(0);
    let y0 = ((t - shadow - 1.0).floor() as i32).max(0);
    let x1 = ((rr + shadow + 1.0).ceil() as i32).min(bw);
    let y1 = ((b + shadow * 1.4 + 1.0).ceil() as i32).min(bh);
    let hgt = (b - t).max(1.0);
    for yy in y0..y1 {
        let py = yy as f32 + 0.5;
        let ny = ((py - t) / hgt).clamp(0.0, 1.0);
        for xx in x0..x1 {
            let px = xx as f32 + 0.5;
            let d = sd_round_box(px, py, l, t, rr, b, rad);
            let cov = (0.5 - d).clamp(0.0, 1.0);
            let idx = (yy * bw + xx) as usize;
            let mut out = buf[idx];
            if cov < 1.0 && shadow > 0.0 {
                let ds = sd_round_box(px, py - shadow * 0.3, l, t, rr, b, rad).max(0.0);
                let shade = (1.0 - ds / (shadow * 0.9)).clamp(0.0, 1.0).powi(2) * 0.32 * alpha * (1.0 - cov);
                if shade > 0.002 {
                    out = over_pm(premult_pm([6.0, 4.0, 16.0], shade), out);
                }
            }
            if cov > 0.001 {
                let col = mix3([46.0, 39.0, 76.0], GLASS, ny);
                out = over_pm(premult_pm(col, cov * GLASS_A * alpha), out);
                let line = outline(d) * rim_a * alpha;
                if line > 0.002 {
                    out = over_pm(premult_pm(rim, line), out);
                }
            }
            buf[idx] = out;
        }
    }
}

/// A filled polygon, anti-aliased with 4×4 samples a pixel: the bubble's tail, the safety chip's shield. `instead`: it takes the place
/// of what is there instead of lying over it.
#[allow(clippy::too_many_arguments)]
pub(super) fn fill_poly(buf: &mut [[f32; 4]], bw: i32, bh: i32, pts: &[(f32, f32)], col: [f32; 3], alpha: f32, instead: bool) {
    if pts.len() < 3 || alpha <= 0.002 {
        return;
    }
    let (mut x0, mut y0, mut x1, mut y1) = (f32::MAX, f32::MAX, f32::MIN, f32::MIN);
    for &(x, y) in pts {
        (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x), y1.max(y));
    }
    let inside = |px: f32, py: f32| {
        let mut odd = false;
        let mut j = pts.len() - 1;
        for i in 0..pts.len() {
            let ((xi, yi), (xj, yj)) = (pts[i], pts[j]);
            if (yi > py) != (yj > py) && px < (xj - xi) * (py - yi) / (yj - yi) + xi {
                odd = !odd;
            }
            j = i;
        }
        odd
    };
    for yy in (y0.floor() as i32).max(0)..(y1.ceil() as i32).min(bh) {
        for xx in (x0.floor() as i32).max(0)..(x1.ceil() as i32).min(bw) {
            let mut n = 0;
            for sy in 0..4 {
                for sx in 0..4 {
                    if inside(xx as f32 + (sx as f32 + 0.5) / 4.0, yy as f32 + (sy as f32 + 0.5) / 4.0) {
                        n += 1;
                    }
                }
            }
            if n > 0 {
                let idx = (yy * bw + xx) as usize;
                let part = n as f32 / 16.0;
                buf[idx] = if instead {
                    let (new, old) = (premult_pm(col, alpha), buf[idx]);
                    std::array::from_fn(|i| old[i] + (new[i] - old[i]) * part)
                } else {
                    over_pm(premult_pm(col, alpha * part), buf[idx])
                };
            }
        }
    }
}

/// A rounded ring `width` thick along the edge of `r` (the guide box).
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_ring(buf: &mut [[f32; 4]], bw: i32, bh: i32, r: [f32; 4], rad: f32, width: f32, col: [f32; 3], alpha: f32) {
    if alpha <= 0.002 {
        return;
    }
    let [l, t, rr, b] = r;
    let rad = rad.min((rr - l) * 0.5).min((b - t) * 0.5).max(0.0);
    let x0 = ((l - 2.0).floor() as i32).max(0);
    let y0 = ((t - 2.0).floor() as i32).max(0);
    let x1 = ((rr + 2.0).ceil() as i32).min(bw);
    let y1 = ((b + 2.0).ceil() as i32).min(bh);
    for yy in y0..y1 {
        let py = yy as f32 + 0.5;
        for xx in x0..x1 {
            let px = xx as f32 + 0.5;
            let d = sd_round_box(px, py, l, t, rr, b, rad);
            let cov = (width * 0.5 + 0.5 - (d + width * 0.5).abs()).clamp(0.0, 1.0) * alpha;
            if cov > 0.002 {
                let idx = (yy * bw + xx) as usize;
                buf[idx] = over_pm(premult_pm(col, cov), buf[idx]);
            }
        }
    }
}

/// Viola's mark from its premultiplied square `src`, `size` pixels across, turned by `angle` (radians) around
/// (cx, cy), at `alpha`; `grey` 0..1 takes its colour away (paused).
#[allow(clippy::too_many_arguments)]
pub(super) fn draw_mark(
    buf: &mut [[f32; 4]],
    bw: i32,
    bh: i32,
    src: &[[f32; 4]],
    cx: f32,
    cy: f32,
    size: f32,
    angle: f32,
    alpha: f32,
    grey: f32,
) {
    let n = (src.len() as f64).sqrt().round() as usize;
    if n < 2 || size < 1.0 || alpha <= 0.002 {
        return;
    }
    let reach = size * 0.75;
    let k = n as f32 / size;
    let (sa, ca) = angle.sin_cos();
    let x0 = ((cx - reach).floor() as i32).max(0);
    let y0 = ((cy - reach).floor() as i32).max(0);
    let x1 = ((cx + reach).ceil() as i32).min(bw);
    let y1 = ((cy + reach).ceil() as i32).min(bh);
    let half = n as f32 * 0.5;
    for yy in y0..y1 {
        let dy = yy as f32 + 0.5 - cy;
        for xx in x0..x1 {
            let dx = xx as f32 + 0.5 - cx;
            let ux = (dx * ca + dy * sa) * k + half - 0.5;
            let uy = (-dx * sa + dy * ca) * k + half - 0.5;
            if ux < 0.0 || uy < 0.0 || ux >= (n - 1) as f32 || uy >= (n - 1) as f32 {
                continue;
            }
            let (ix, iy) = (ux as usize, uy as usize);
            let (fx, fy) = (ux - ix as f32, uy - iy as f32);
            let i = iy * n + ix;
            let (a, b, c, d) = (src[i], src[i + 1], src[i + n], src[i + n + 1]);
            let mut px = [0.0f32; 4];
            for ch in 0..4 {
                let top = a[ch] + (b[ch] - a[ch]) * fx;
                let low = c[ch] + (d[ch] - c[ch]) * fx;
                px[ch] = (top + (low - top) * fy) * alpha;
            }
            if px[3] <= 0.3 {
                continue;
            }
            if grey > 0.0 {
                let lum = 0.3 * px[0] + 0.59 * px[1] + 0.11 * px[2];
                for v in px.iter_mut().take(3) {
                    *v += (lum - *v) * grey;
                }
            }
            let idx = (yy * bw + xx) as usize;
            buf[idx] = over_pm(px, buf[idx]);
        }
    }
}

/// A premultiplied colour (0 to 255) as one pixel of a layered window. (Not `round`: a function call per channel here.)
#[inline]
pub(super) fn pack(c: [f32; 4]) -> u32 {
    if c[3] < 0.5 {
        return 0;
    }
    let a = (c[3] + 0.5).min(255.0) as u32;
    let ch = |v: f32| ((v + 0.5).min(255.0) as u32).min(a);
    (a << 24) | (ch(c[0]) << 16) | (ch(c[1]) << 8) | ch(c[2])
}

/// The logo at this size, premultiplied (area average of the 96 px original).
pub(super) fn scaled_mark(size: i32) -> Vec<[f32; 4]> {
    scaled_rgba(MARK, size)
}

/// Any 96 x 96 straight-RGBA mark at this size, premultiplied.
pub(super) fn scaled_rgba(src: &[u8], size: i32) -> Vec<[f32; 4]> {
    let n = size.max(8) as usize;
    let step = 96.0 / n as f64;
    let mut out = vec![[0.0f32; 4]; n * n];
    for y in 0..n {
        for x in 0..n {
            let (y0, x0) = ((y as f64 * step) as usize, (x as f64 * step) as usize);
            let y1 = (((y + 1) as f64 * step).ceil() as usize).clamp(y0 + 1, 96);
            let x1 = (((x + 1) as f64 * step).ceil() as usize).clamp(x0 + 1, 96);
            let mut sum = [0.0f32; 4];
            for sy in y0..y1 {
                for sx in x0..x1 {
                    let i = (sy * 96 + sx) * 4;
                    let a = src[i + 3] as f32;
                    for k in 0..3 {
                        sum[k] += src[i + k] as f32 * a / 255.0;
                    }
                    sum[3] += a;
                }
            }
            let count = ((y1 - y0) * (x1 - x0)) as f32;
            out[y * n + x] = sum.map(|v| v / count);
        }
    }
    out
}
