//! One see-through window and its pixels: text goes on top of what was painted, then all of it to the screen at once.
use super::*;

/// Offscreen 32-bit DIB + reusable GDI grayscale-AA text mask for `UpdateLayeredWindow`.
pub(super) struct LayerSurface {
    pub(super) hwnd: HWND,
    pub(super) dc: HDC,
    pub(super) bmp: HBITMAP,
    pub(super) bits: *mut u32,
    pub(super) mask_dc: HDC,
    pub(super) mask_bmp: HBITMAP,
    pub(super) mask_bits: *mut u32,
    pub(super) w: i32,
    pub(super) h: i32,
    pub(super) x: i32,
    pub(super) y: i32,
    pub(super) alpha: f64,
    pub(super) buf: Vec<[f32; 4]>,
}

impl LayerSurface {
    pub(super) unsafe fn new(hwnd: HWND, x: i32, y: i32, w: i32, h: i32, alpha: f64) -> Option<Self> {
        let w = w.max(1);
        let h = h.max(1);
        let screen = GetDC(None);
        let dc = CreateCompatibleDC(Some(screen));
        let mask_dc = CreateCompatibleDC(Some(screen));
        let bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h,
                biPlanes: 1,
                biBitCount: 32,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut bits: *mut core::ffi::c_void = std::ptr::null_mut();
        let mut mask_bits: *mut core::ffi::c_void = std::ptr::null_mut();
        let bmp = CreateDIBSection(Some(screen), &bmi, DIB_RGB_COLORS, &mut bits, None, 0).ok()?;
        let mask_bmp =
            CreateDIBSection(Some(screen), &bmi, DIB_RGB_COLORS, &mut mask_bits, None, 0).ok()?;
        ReleaseDC(None, screen);
        SelectObject(dc, bmp.into());
        SelectObject(mask_dc, mask_bmp.into());
        Some(LayerSurface {
            hwnd,
            dc,
            bmp,
            bits: bits as *mut u32,
            mask_dc,
            mask_bmp,
            mask_bits: mask_bits as *mut u32,
            w,
            h,
            x,
            y,
            alpha,
            buf: vec![[0.0; 4]; (w * h) as usize],
        })
    }

    pub(super) unsafe fn resize(&mut self, w: i32, h: i32) {
        let w = w.max(1);
        let h = h.max(1);
        if w == self.w && h == self.h {
            return;
        }
        let _ = DeleteDC(self.dc);
        let _ = DeleteObject(self.bmp.into());
        let _ = DeleteDC(self.mask_dc);
        let _ = DeleteObject(self.mask_bmp.into());
        if let Some(fresh) = Self::new(self.hwnd, self.x, self.y, w, h, self.alpha) {
            *self = fresh;
        }
    }

    pub(super) unsafe fn free(&self) {
        let _ = DeleteDC(self.dc);
        let _ = DeleteObject(self.bmp.into());
        let _ = DeleteDC(self.mask_dc);
        let _ = DeleteObject(self.mask_bmp.into());
    }

    /// Renders grayscale-antialiased text via `DrawTextW` on `mask_dc` and composites `color` onto `self.buf`.
    #[allow(clippy::too_many_arguments)]
    pub(super) unsafe fn draw_text(
        &mut self,
        f: HFONT,
        color: u32,
        s: &str,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        flags: DRAW_TEXT_FORMAT,
    ) {
        self.draw_text_a(f, color, s, x, y, w, h, flags, 1.0);
    }

    /// `draw_text` at `alpha` (for cross-fades).
    #[allow(clippy::too_many_arguments)]
    pub(super) unsafe fn draw_text_a(
        &mut self,
        f: HFONT,
        color: u32,
        s: &str,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        flags: DRAW_TEXT_FORMAT,
        alpha: f32,
    ) {
        if w <= 0 || h <= 0 || s.is_empty() || alpha <= 0.002 {
            return;
        }
        let x0 = x.max(0);
        let y0 = y.max(0);
        let x1 = (x + w).min(self.w);
        let y1 = (y + h).min(self.h);
        if x1 <= x0 || y1 <= y0 {
            return;
        }

        // Clear only the target rect in mask_bits to 0x00000000
        let mpx = std::slice::from_raw_parts_mut(self.mask_bits, (self.w * self.h) as usize);
        for yy in y0..y1 {
            let row = (yy * self.w) as usize;
            mpx[row + x0 as usize..row + x1 as usize].fill(0);
        }

        let old = SelectObject(self.mask_dc, f.into());
        SetBkMode(self.mask_dc, TRANSPARENT);
        SetTextColor(self.mask_dc, COLORREF(0x00FFFFFF));
        let mut r = RECT {
            left: x,
            top: y,
            right: x + w,
            bottom: y + h,
        };
        let mut wbuf = wide(s);
        let single = if flags.0 & DT_WORDBREAK.0 != 0 {
            DRAW_TEXT_FORMAT(0)
        } else {
            DT_SINGLELINE
        };
        DrawTextW(
            self.mask_dc,
            &mut wbuf,
            &mut r,
            flags | single | DT_NOPREFIX | DT_NOCLIP,
        );
        SelectObject(self.mask_dc, old);
        let _ = GdiFlush();

        let col = c_rgb(color);
        for yy in y0..y1 {
            let row = (yy * self.w) as usize;
            for xx in x0..x1 {
                let raw = mpx[row + xx as usize];
                let cov = (raw & 0xFF) as f32 / 255.0 * alpha;
                if cov > 0.002 {
                    self.buf[row + xx as usize] =
                        over_pm(premult_pm(col, cov), self.buf[row + xx as usize]);
                }
            }
        }
    }

    /// Presents `self.buf` stretched row by row and column by column: `wide(v)` is the width of the row at height v
    /// (0 at `from`, 1 at the far edge) and `tall(u)` the height of the column at u (-1 left, 1 right).
    pub(super) unsafe fn commit_bent(
        &mut self,
        from: f32,
        wide: impl Fn(f32) -> f32,
        tall: impl Fn(f32) -> f32,
        fade: f32,
    ) {
        let (w, h) = (self.w as usize, self.h as usize);
        let mid = w as f32 * 0.5;
        let reach = from.max(h as f32 - from).max(1.0);
        let columns: Vec<f32> = (0..w)
            .map(|x| 1.0 / tall((x as f32 + 0.5 - mid) / mid).max(0.02))
            .collect();
        let px = std::slice::from_raw_parts_mut(self.bits, w * h);
        for y in 0..h {
            let off = y as f32 + 0.5 - from;
            let narrow = 1.0 / wide((off.abs() / reach).min(1.0)).max(0.02);
            for x in 0..w {
                let sx = mid + (x as f32 + 0.5 - mid) * narrow - 0.5;
                let sy = from + off * columns[x] - 0.5;
                let out = &mut px[y * w + x];
                if sx < 0.0 || sy < 0.0 || sx >= w as f32 - 1.0 || sy >= h as f32 - 1.0 {
                    *out = 0;
                    continue;
                }
                let (x0, y0) = (sx as usize, sy as usize);
                let (fx, fy) = (sx - x0 as f32, sy - y0 as f32);
                let i = y0 * w + x0;
                let (a, b, c, d) = (self.buf[i], self.buf[i + 1], self.buf[i + w], self.buf[i + w + 1]);
                let at = |k: usize| {
                    let top = a[k] + (b[k] - a[k]) * fx;
                    let low = c[k] + (d[k] - c[k]) * fx;
                    (top + (low - top) * fy) * fade
                };
                *out = pack([at(0), at(1), at(2), at(3)]);
            }
        }
        self.present();
    }

    /// Packs `self.buf` into the 32-bit premultiplied BGRA DIB and commits via `UpdateLayeredWindow`.
    pub(super) unsafe fn commit(&mut self) {
        let px = std::slice::from_raw_parts_mut(self.bits, (self.w * self.h) as usize);
        for (out, c) in px.iter_mut().zip(&self.buf) {
            *out = pack(*c);
        }
        self.present();
    }

    pub(super) unsafe fn present(&self) {
        let pos = POINT {
            x: self.x,
            y: self.y,
        };
        let size = SIZE {
            cx: self.w,
            cy: self.h,
        };
        let src = POINT { x: 0, y: 0 };
        let blend = BLENDFUNCTION {
            BlendOp: AC_SRC_OVER as u8,
            BlendFlags: 0,
            SourceConstantAlpha: (self.alpha.clamp(0.0, 1.0) * 255.0).round() as u8,
            AlphaFormat: AC_SRC_ALPHA as u8,
        };
        let screen = GetDC(None);
        let _ = UpdateLayeredWindow(
            self.hwnd,
            Some(screen),
            Some(&pos),
            Some(&size),
            Some(self.dc),
            Some(&src),
            COLORREF(0),
            Some(&blend),
            ULW_ALPHA,
        );
        ReleaseDC(None, screen);
    }

    pub(super) unsafe fn set_pos_alpha(&mut self, x: i32, y: i32, alpha: f64) {
        self.x = x;
        self.y = y;
        self.alpha = alpha;
        self.present();
        let _ = SetWindowPos(
            self.hwnd,
            Some(HWND_TOPMOST),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        );
    }
}
