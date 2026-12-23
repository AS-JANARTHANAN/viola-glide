//! Numbers drawn on a picture, so a model can name a place by its number.
use super::*;

/// The ten digits as Windows draws them (how much of each pixel is covered), for the number tags.
pub(super) struct Digits {
    pub(super) h: usize,
    pub(super) glyphs: Vec<(usize, Vec<u8>)>,
}

impl Digits {
    pub(super) fn new() -> Result<Digits, String> {
        unsafe {
            let mem = CreateCompatibleDC(None);
            let (w, h) = (24, 15);
            let (bmp, bits) = bitmap(mem, w, h)?;
            let face: Vec<u16> = "Segoe UI Semibold\0".encode_utf16().collect();
            let font = CreateFontW(
                -12, 0, 0, 0, 600, 0, 0, 0, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                ANTIALIASED_QUALITY, 0, PCWSTR(face.as_ptr()),
            );
            SelectObject(mem, HGDIOBJ(bmp.0));
            SelectObject(mem, HGDIOBJ(font.0));
            SetBkMode(mem, TRANSPARENT);
            SetTextColor(mem, COLORREF(0x00FF_FFFF));
            let n = (w * h) as usize;
            let mut glyphs = Vec::new();
            for d in 0..10u16 {
                std::ptr::write_bytes(bits, 0, n * 4);
                let text = [b'0' as u16 + d];
                let mut size = Default::default();
                let _ = GetTextExtentPoint32W(mem, &text, &mut size);
                let _ = TextOutW(mem, 0, -1, &text);
                let px = std::slice::from_raw_parts(bits, n * 4);
                glyphs.push((size.cx.clamp(1, w) as usize, px.chunks_exact(4).map(|p| p[1]).collect()));
            }
            let _ = DeleteDC(mem);
            let _ = DeleteObject(HGDIOBJ(font.0));
            let _ = DeleteObject(HGDIOBJ(bmp.0));
            Ok(Digits { h: h as usize, glyphs })
        }
    }

    /// A pink outline with its number on a small tag, as the model is told to expect.
    pub(super) fn mark(&self, pic: &mut Picture, n: u64, l: f64, t: f64, r: f64, b: f64) {
        const PINK: [u8; 3] = [153, 72, 236];
        if r <= 0.0 || b <= 0.0 || l >= pic.w as f64 || t >= pic.h as f64 || r - l < 2.0 {
            return;
        }
        let (l, t, r, b) = (l as i32, t as i32, r as i32, b as i32);
        pic.fill(l, t, r, t + 1, PINK);
        pic.fill(l, b - 1, r, b, PINK);
        pic.fill(l, t, l + 1, b, PINK);
        pic.fill(r - 1, t, r, b, PINK);
        let text: Vec<&(usize, Vec<u8>)> =
            n.to_string().bytes().map(|c| &self.glyphs[(c - b'0') as usize]).collect();
        let wide: usize = text.iter().map(|g| g.0).sum();
        let (x, y) = (l.max(0), if t >= 15 { t - 15 } else { t.max(0) });
        pic.fill(x, y, x + wide as i32 + 6, y + 15, PINK);
        let mut at = x as usize + 3;
        for (gw, cover) in text {
            for gy in 0..self.h.min(pic.h.saturating_sub(y as usize)) {
                for gx in 0..(*gw).min(pic.w.saturating_sub(at)) {
                    let c = cover[gy * 24 + gx] as u32;
                    let p = ((y as usize + gy) * pic.w + at + gx) * 4;
                    for v in &mut pic.px[p..p + 3] {
                        *v = ((*v as u32 * (255 - c) + 255 * c) / 255) as u8;
                    }
                }
            }
            at += gw;
        }
    }
}
