//! A picture in memory: comparing, making it smaller, and writing it as text for a model.
use super::*;

/// A picture in memory: four bytes a pixel (blue, green, red, unused), rows from top to bottom.
pub struct Picture {
    pub w: usize,
    pub h: usize,
    pub px: Vec<u8>,
}

pub type Grid = Vec<u8>;

/// Brightness at 256 x 160 points of a picture whose rows are `pitch` bytes apart.
pub fn grid_of(data: &[u8], pitch: usize, w: usize, h: usize) -> Grid {
    let mut out = Vec::with_capacity(GW * GH);
    for gy in 0..GH {
        let row = ((2 * gy + 1) * h / (2 * GH)).min(h - 1) * pitch;
        for gx in 0..GW {
            let p = row + ((2 * gx + 1) * w / (2 * GW)).min(w - 1) * 4;
            let (b, g, r) = (data[p] as u32, data[p + 1] as u32, data[p + 2] as u32);
            out.push(((r * 19595 + g * 38470 + b * 7471 + 0x8000) >> 16) as u8);
        }
    }
    out
}

/// The part that differs, as fractions (left, top, right, bottom), and how much of the picture that is.
/// `skip` is a part that doesn't count: a pressed button's own outline is not a result.
pub fn differs(a: &Grid, b: &Grid, skip: Option<[f64; 4]>) -> (Option<[f64; 4]>, f64) {
    let hole = skip.map(|s| {
        let at = |v: f64, n: usize| (v.max(0.0) * n as f64) as usize;
        (
            at(s[0], GW).saturating_sub(2),
            at(s[1], GH).saturating_sub(2),
            at(s[2], GW) + 3,
            at(s[3], GH) + 3,
        )
    });
    let (mut x0, mut y0, mut x1, mut y1, mut n) = (GW, GH, 0, 0, 0usize);
    for y in 0..GH {
        for x in 0..GW {
            let i = y * GW + x;
            if (a[i] as i16 - b[i] as i16).abs() <= LEVEL {
                continue;
            }
            if hole.is_some_and(|(l, t, r, b)| x >= l && x < r && y >= t && y < b) {
                continue;
            }
            n += 1;
            x0 = x0.min(x);
            x1 = x1.max(x + 1);
            y0 = y0.min(y);
            y1 = y1.max(y + 1);
        }
    }
    let share = n as f64 / (GW * GH) as f64;
    if n < CARET {
        return (None, share);
    }
    let f = |v: usize, n: usize| v as f64 / n as f64;
    (Some([f(x0, GW), f(y0, GH), f(x1, GW), f(y1, GH)]), share)
}

/// Smaller by averaging the area each new pixel covers: text stays readable, nothing is skipped.
pub fn shrink(src: &Picture, w: usize) -> Picture {
    let h = (src.h * w + src.w / 2) / src.w;
    let spans = |from: usize, to: usize| -> Vec<(usize, Vec<u32>)> {
        let step = from as f64 / to as f64;
        (0..to)
            .map(|i| {
                let (a, b) = (i as f64 * step, ((i + 1) as f64 * step).min(from as f64));
                let first = a as usize;
                let last = (b.ceil() as usize).min(from).max(first + 1);
                let mut part: Vec<u32> = (first..last)
                    .map(|k| {
                        let cover = (b.min((k + 1) as f64) - a.max(k as f64)).max(0.0);
                        (cover / step * 1024.0).round() as u32
                    })
                    .collect();
                let sum: u32 = part.iter().sum();
                part[0] = part[0] + 1024 - sum.min(1024 + part[0]); // exactly 1024 in all
                (first, part)
            })
            .collect()
    };
    let (cols, rows) = (spans(src.w, w), spans(src.h, h));
    let mut wide = vec![0u16; w * src.h * 3]; // each row made narrower first (values times 64)
    for (row, out) in src
        .px
        .chunks_exact(src.w * 4)
        .zip(wide.chunks_exact_mut(w * 3))
    {
        for ((first, part), o) in cols.iter().zip(out.chunks_exact_mut(3)) {
            let mut sum = [0u32; 3];
            for (p, k) in row[first * 4..].chunks_exact(4).zip(part) {
                sum[0] += p[0] as u32 * k;
                sum[1] += p[1] as u32 * k;
                sum[2] += p[2] as u32 * k;
            }
            for c in 0..3 {
                o[c] = (sum[c] >> 4) as u16;
            }
        }
    }
    let mut px = vec![255u8; w * h * 4];
    let mut line = vec![0u32; w * 3];
    for ((first, part), out) in rows.iter().zip(px.chunks_exact_mut(w * 4)) {
        line.fill(0);
        for (i, k) in part.iter().enumerate() {
            let from = &wide[(first + i) * w * 3..(first + i + 1) * w * 3];
            for (l, v) in line.iter_mut().zip(from) {
                *l += *v as u32 * k;
            }
        }
        for (o, l) in out.chunks_exact_mut(4).zip(line.chunks_exact(3)) {
            for c in 0..3 {
                o[c] = ((l[c] + 0x8000) >> 16).min(255) as u8;
            }
        }
    }
    Picture { w, h, px }
}

impl Picture {
    pub(super) fn fill(&mut self, l: i32, t: i32, r: i32, b: i32, bgr: [u8; 3]) {
        let (l, r) = (l.clamp(0, self.w as i32) as usize, r.clamp(0, self.w as i32) as usize);
        let (t, b) = (t.clamp(0, self.h as i32) as usize, b.clamp(0, self.h as i32) as usize);
        for y in t..b {
            for p in self.px[(y * self.w + l) * 4..(y * self.w + r.max(l)) * 4].chunks_exact_mut(4) {
                p[..3].copy_from_slice(&bgr);
            }
        }
    }

    /// All black: Windows gave no picture (locked screen, protected window).
    pub(super) fn is_black(&self) -> bool {
        self.px.chunks_exact(4).all(|p| p[0] | p[1] | p[2] == 0)
    }

    pub(super) fn jpeg(&self) -> Result<Vec<u8>, String> {
        let mut out = Vec::new();
        for quality in [62, 48, 36] {
            out.clear();
            jpeg_encoder::Encoder::new(&mut out, quality)
                .encode(&self.px, self.w as u16, self.h as u16, jpeg_encoder::ColorType::Bgra)
                .map_err(|e| e.to_string())?;
            if out.len() < 330_000 {
                break;
            }
        }
        Ok(out)
    }
}

pub fn base64(data: &[u8]) -> String {
    const ABC: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for c in data.chunks(3) {
        let v = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            out.push(if i <= c.len() { ABC[(v >> (18 - 6 * i)) as usize & 63] as char } else { '=' });
        }
    }
    out
}

pub(super) fn bitmap(dc: HDC, w: i32, h: i32) -> Result<(HBITMAP, *mut u8), String> {
    let info = BITMAPINFO {
        bmiHeader: BITMAPINFOHEADER {
            biSize: size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: w,
            biHeight: -h,
            biPlanes: 1,
            biBitCount: 32,
            ..Default::default()
        },
        ..Default::default()
    };
    let mut bits = std::ptr::null_mut();
    let bmp = unsafe { CreateDIBSection(Some(dc), &info, DIB_RGB_COLORS, &mut bits, None, 0) }
        .map_err(|e| e.message())?;
    Ok((bmp, bits as *mut u8))
}

/// A part of the desktop as it is shown now.
pub(super) fn grab(l: i32, t: i32, r: i32, b: i32) -> Result<Picture, String> {
    let (w, h) = (r - l, b - t);
    if w <= 0 || h <= 0 {
        return Err("nothing to picture".into());
    }
    unsafe {
        let screen = GetDC(None);
        let mem = CreateCompatibleDC(Some(screen));
        let made = bitmap(mem, w, h).and_then(|(bmp, bits)| {
            let old = SelectObject(mem, HGDIOBJ(bmp.0));
            let done = BitBlt(mem, 0, 0, w, h, Some(screen), l, t, SRCCOPY).map_err(|e| e.message());
            let px = done.map(|_| std::slice::from_raw_parts(bits, (w * h * 4) as usize).to_vec());
            SelectObject(mem, old);
            let _ = DeleteObject(HGDIOBJ(bmp.0));
            px
        });
        let _ = DeleteDC(mem);
        ReleaseDC(None, screen);
        made.map(|px| Picture { w: w as usize, h: h as usize, px })
    }
}
