//! Viola's own cursor: how it looks, flies and fades. The user's pointer is never moved by it.
use super::*;

/// The window is SIDE x SIDE; the cursor's tip sits at (TIP, TIP) inside it, with room for the ripple
/// and cursor up to 225% DPI.
pub const SIDE: i32 = 112;

pub const TIP: f64 = 30.0;

/// Viola's cursor: lavender jelly-glass arrow, 128 x 128, premultiplied ONCE (from assets/viola_cursor.png).
pub const CURSOR_MASTER: &[u8] = include_bytes!("../../assets/viola_cursor_128.rgba");

pub const MASTER_N: usize = 128;

/// Where the cropped cursor's top-left tip sits in the 128x128 master (from assets/cursor_meta.json).
pub const MASTER_TIP_X: f64 = 5.767;

pub const MASTER_TIP_Y: f64 = 5.274;

/// Size of the whole master on screen at 100% scale.
pub(super) const CURSOR_PX: f64 = 21.0;

/// How long the cursor stays after it arrived or pressed, and how long it takes to fade.
pub(super) const CURSOR_STAYS_MS: u64 = 450;

pub(super) const CURSOR_FADE_MS: f64 = 160.0;

pub(super) struct Pointer {
    pub(super) hwnd: HWND,
    pub(super) dc: HDC,
    pub(super) bmp: HBITMAP,
    pub(super) bits: *mut u32,
    pub(super) scale: f64,
    pub(super) reduced: bool,
    pub(super) x: f64,
    pub(super) y: f64,
    pub(super) from: (f64, f64),
    pub(super) to: (f64, f64),
    pub(super) start: Instant,
    pub(super) flight_ms: f64,
    pub(super) moving: bool,
    pub(super) shown: bool,
    pub(super) ripple: Option<Instant>,
    /// When it goes away again: it is only there for a click.
    pub(super) until: Instant,
    pub(super) alpha: u8,
    pub(super) sprite: Sprite,
}

/// The cursor at its size on this screen, premultiplied RGBA in 0..=255, with its tip aligned on (TIP, TIP).
pub struct Sprite {
    pub n: usize,
    pub px: Vec<[f32; 4]>,
    pub off_x: i32,
    pub off_y: i32,
}

impl Sprite {
    /// Area-averages the premultiplied master down to `n` x `n` so glass edges stay crisp without shimmering.
    pub fn new(n: usize) -> Sprite {
        let n = n.clamp(8, MASTER_N);
        let k = MASTER_N as f64 / n as f64;
        let mut px = vec![[0f32; 4]; n * n];
        for oy in 0..n {
            for ox in 0..n {
                let (x0, x1) = (ox as f64 * k, (ox + 1) as f64 * k);
                let (y0, y1) = (oy as f64 * k, (oy + 1) as f64 * k);
                let mut acc = [0f64; 4];
                let mut area = 0.0;
                let mut sy = y0.floor() as usize;
                while (sy as f64) < y1 && sy < MASTER_N {
                    let wy = (y1.min(sy as f64 + 1.0) - y0.max(sy as f64)).max(0.0);
                    let mut sx = x0.floor() as usize;
                    while (sx as f64) < x1 && sx < MASTER_N {
                        let wx = (x1.min(sx as f64 + 1.0) - x0.max(sx as f64)).max(0.0);
                        let i = (sy * MASTER_N + sx) * 4;
                        for c in 0..4 {
                            acc[c] += CURSOR_MASTER[i + c] as f64 * wx * wy;
                        }
                        area += wx * wy;
                        sx += 1;
                    }
                    sy += 1;
                }
                if area > 0.0 {
                    px[oy * n + ox] = acc.map(|v| (v / area) as f32);
                }
            }
        }
        let off_x = (TIP - MASTER_TIP_X * n as f64 / MASTER_N as f64).round() as i32;
        let off_y = (TIP - MASTER_TIP_Y * n as f64 / MASTER_N as f64).round() as i32;
        Sprite {
            n,
            px,
            off_x,
            off_y,
        }
    }

    pub fn for_scale(s: f64) -> Sprite {
        Sprite::new((CURSOR_PX * s).round() as usize)
    }

    /// The sprite's pixel at window position (x, y), clear outside it.
    pub fn at(&self, x: i32, y: i32) -> [f32; 4] {
        let (sx, sy) = (x - self.off_x, y - self.off_y);
        if sx < 0 || sy < 0 || sx as usize >= self.n || sy as usize >= self.n {
            return [0.0; 4];
        }
        self.px[sy as usize * self.n + sx as usize]
    }
}

/// Premultiplied `top` over `under`.
pub(super) fn over(top: [f32; 4], under: [f32; 4]) -> [f32; 4] {
    let k = 1.0 - top[3] / 255.0;
    [
        top[0] + under[0] * k,
        top[1] + under[1] * k,
        top[2] + under[2] * k,
        top[3] + under[3] * k,
    ]
}

/// One window pixel: soft shadow, tap ripple round the tip, jelly-glass cursor on top.
pub fn cursor_pixel(sprite: &Sprite, s: f64, x: i32, y: i32, ring: Option<(f64, f64)>) -> [f32; 4] {
    let (dx, dy) = ((1.4 * s).round() as i32, (2.2 * s).round() as i32);
    let sh = sprite.at(x - dx, y - dy)[3] * 0.28;
    let mut out = [18.0 * sh / 255.0, 14.0 * sh / 255.0, 32.0 * sh / 255.0, sh];
    if let Some((r, a)) = ring {
        let d = ((x as f64 + 0.5 - TIP).powi(2) + (y as f64 + 0.5 - TIP).powi(2)).sqrt();
        let cover = (1.6 * s + 0.5 - (d - r).abs()).clamp(0.0, 1.0) * a;
        if cover > 0.0 {
            let al = (cover * 255.0) as f32;
            out = over(
                [
                    125.0 * al / 255.0,
                    202.0 * al / 255.0,
                    251.0 * al / 255.0,
                    al,
                ],
                out,
            );
        }
    }
    over(sprite.at(x, y), out)
}

impl Pointer {
    pub(super) unsafe fn new(dpi: u32, x: i32, y: i32, reduced: bool) -> Option<Pointer> {
        let hwnd = popup(WS_EX_LAYERED | WS_EX_TRANSPARENT, x, y, SIDE, SIDE);
        if hwnd.is_invalid() {
            return None;
        }
        let screen = GetDC(None);
        let dc = CreateCompatibleDC(Some(screen));
        let bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: SIDE,
                biHeight: -SIDE,
                biPlanes: 1,
                biBitCount: 32,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut bits: *mut core::ffi::c_void = std::ptr::null_mut();
        let bmp = CreateDIBSection(Some(screen), &bmi, DIB_RGB_COLORS, &mut bits, None, 0).ok();
        ReleaseDC(None, screen);
        let bmp = bmp?;
        SelectObject(dc, bmp.into());
        let scale = dpi as f64 / 96.0;
        let mut p = Pointer {
            hwnd,
            dc,
            bmp,
            bits: bits as *mut u32,
            scale,
            reduced,
            x: x as f64,
            y: y as f64,
            from: (x as f64, y as f64),
            to: (x as f64, y as f64),
            start: Instant::now(),
            flight_ms: 0.0,
            moving: false,
            shown: false,
            ripple: None,
            until: Instant::now(),
            alpha: 255,
            sprite: Sprite::for_scale(scale),
        };
        p.render(None);
        Some(p)
    }

    /// Stays for this click: `ms` of flight, a moment to be seen, then it fades.
    pub(super) fn stay(&mut self, ms: f64) {
        self.until = Instant::now() + Duration::from_millis(ms.max(0.0) as u64 + CURSOR_STAYS_MS);
        self.alpha = 255;
    }

    pub(super) fn fly(&mut self, x: f64, y: f64, ms: f64) {
        self.stay(ms);
        if !self.shown {
            self.x = if self.reduced {
                x
            } else {
                x - 36.0 * self.scale
            };
            self.y = if self.reduced {
                y
            } else {
                y - 48.0 * self.scale
            };
            self.shown = true;
            unsafe {
                let _ = ShowWindow(self.hwnd, SW_SHOWNOACTIVATE);
            }
        }
        if self.reduced || ms <= 0.0 {
            self.x = x;
            self.y = y;
            self.moving = false;
            unsafe {
                self.render(None);
            }
            return;
        }
        self.from = (self.x, self.y);
        self.to = (x, y);
        self.start = Instant::now();
        self.flight_ms = ms;
        self.moving = true;
    }

    /// `hold`: a question on the board shows with it where its answers are.
    pub(super) unsafe fn step(&mut self, now: Instant, hold: bool) -> bool {
        let mut ring = None;
        if self.shown && !hold && !self.moving && now >= self.until {
            let k = now.duration_since(self.until).as_secs_f64() * 1000.0 / CURSOR_FADE_MS;
            if k >= 1.0 || self.reduced {
                self.shown = false;
                self.ripple = None;
                let _ = ShowWindow(self.hwnd, SW_HIDE);
                return false;
            }
            self.alpha = (255.0 * (1.0 - k)) as u8;
            self.render(None);
            return true;
        }
        if let Some(r) = self.ripple {
            if self.reduced {
                self.ripple = None;
            } else {
                let k = now.duration_since(r).as_secs_f64() / 0.38;
                if k >= 1.0 {
                    self.ripple = None;
                } else {
                    ring = Some(((5.0 + 16.0 * k) * self.scale, 0.88 * (1.0 - k)));
                }
            }
        }
        if !self.moving && ring.is_none() && self.ripple.is_none() {
            return false;
        }
        if self.moving {
            let k = (now.duration_since(self.start).as_secs_f64() * 1000.0
                / self.flight_ms.max(1.0))
            .min(1.0);
            self.x = ease(self.from.0, self.to.0, k);
            self.y = ease(self.from.1, self.to.1, k);
            if k >= 1.0 {
                self.moving = false;
            }
        }
        self.render(ring);
        true
    }

    /// Draws the cursor (and optional ripple) and positions the window so the tip sits on `(x, y)`.
    pub(super) unsafe fn render(&mut self, ring: Option<(f64, f64)>) {
        let px = std::slice::from_raw_parts_mut(self.bits, (SIDE * SIDE) as usize);
        for yy in 0..SIDE {
            for xx in 0..SIDE {
                px[(yy * SIDE + xx) as usize] = pack(cursor_pixel(&self.sprite, self.scale, xx, yy, ring));
            }
        }
        let pos = POINT {
            x: (self.x - TIP).round() as i32,
            y: (self.y - TIP).round() as i32,
        };
        let size = SIZE { cx: SIDE, cy: SIDE };
        let src = POINT { x: 0, y: 0 };
        let blend = BLENDFUNCTION {
            BlendOp: AC_SRC_OVER as u8,
            BlendFlags: 0,
            SourceConstantAlpha: self.alpha,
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
        if self.shown {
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
}
