//! Guide mode: a box round what the user should press, with a few words beside it.
use super::*;

/// What stays of a window's title while the same page is shown: no counters, times or "not saved" marks.
pub(super) fn page_name(title: &str) -> String {
    title.chars().filter(|c| c.is_alphabetic()).collect()
}

/// The window and page in front; None while it is Viola's own (the user types in the bar) or nothing is.
pub(super) unsafe fn page_in_front() -> Option<(isize, String)> {
    let h = GetForegroundWindow();
    let mut pid = 0u32;
    windows::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId(h, Some(&mut pid));
    (!h.is_invalid() && pid != std::process::id()).then(|| (h.0 as isize, page_name(&win::title_of(h))))
}

/// Where the guide box (window, ring, words; all in screen points) goes: round `at`, inside `mon`, the words above it, or below
/// when there is no room (Glide's cursor hangs down from the middle of it).
pub(super) fn guide_layout(at: RECT, words: (i32, i32), pad: i32, gap: i32, mon: RECT) -> (RECT, RECT, RECT) {
    let room = (pad + gap).max(1);
    let within = |v: i32, lo: i32, hi: i32| v.clamp(lo, hi.max(lo));
    let ring = RECT {
        left: within(at.left - pad, mon.left + gap, mon.right - 4 * room),
        top: within(at.top - pad, mon.top + gap, mon.bottom - 4 * room),
        right: within(at.right + pad, mon.left + 4 * room, mon.right - gap),
        bottom: within(at.bottom + pad, mon.top + 4 * room, mon.bottom - gap),
    };
    let (w, h) = words;
    let left = within((ring.left + ring.right - w) / 2, mon.left + gap, mon.right - gap - w);
    let top = if ring.top - gap - h >= mon.top + gap {
        ring.top - gap - h
    } else if ring.bottom + gap + h <= mon.bottom - gap {
        ring.bottom + gap
    } else {
        ring.top + gap // it fills the screen: inside
    };
    let text = RECT { left, top, right: left + w, bottom: top + h };
    let all = RECT {
        left: ring.left.min(text.left) - gap,
        top: ring.top.min(text.top) - gap,
        right: ring.right.max(text.right) + gap,
        bottom: ring.bottom.max(text.bottom) + gap,
    };
    (all, ring, text)
}

impl Ui {
    /// The box round what the user should press. Clicks go through it.
    pub(super) unsafe fn show_guide(&mut self, at: RECT, text: &str) {
        let text = chars(&text.split_whitespace().collect::<Vec<_>>().join(" "), 48);
        let f = if indic(&text) { self.fonts.chip_in } else { self.fonts.chip };
        let (pad, gap, shadow) = (self.sx(6.0), self.sx(8.0), self.sxf(6.0));
        let words = if text.is_empty() {
            (0, 0)
        } else {
            (text_w(self.guide.dc, f, &text) + self.sx(26.0), line_h(self.guide.dc, f) + self.sx(12.0))
        };
        let mon = monitor_work_at((at.left + at.right) / 2, (at.top + at.bottom) / 2);
        let (all, ring, pill) = guide_layout(at, words, pad, gap, mon);
        let (w, h) = (all.right - all.left, all.bottom - all.top);
        self.guide.resize(w, h);
        self.guide.buf.fill([0.0; 4]);
        let own = |r: RECT| [(r.left - all.left) as f32, (r.top - all.top) as f32, (r.right - all.left) as f32, (r.bottom - all.top) as f32];
        let (r, rad, wide, thin) = (own(ring), self.sxf(9.0), self.sxf(7.0), self.sxf(2.0));
        draw_glow(&mut self.guide.buf, w, h, r, rad, wide, VIOLET, 0.3);
        draw_ring(&mut self.guide.buf, w, h, r, rad, thin, LAVENDER, 1.0);
        if !text.is_empty() {
            let p = own(pill);
            draw_glass(&mut self.guide.buf, w, h, p, (p[3] - p[1]) * 0.5, 1.0, VIOLET, 0.8, shadow);
            let one = DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS;
            self.guide.draw_text(f, ON_GLASS, &text, p[0] as i32, p[1] as i32, words.0, words.1, one);
        }
        self.guide.commit();
        let _ = GetAsyncKeyState(VK_LBUTTON.0 as i32); // a click from before doesn't count
        self.guide_until = Some(Instant::now() + Duration::from_secs(30));
        self.guide_on = page_in_front();
        self.anims.retain(|a| a.hwnd != self.guide.hwnd);
        self.guide.set_pos_alpha(all.left, all.top, 0.0);
        let _ = ShowWindow(self.guide.hwnd, SW_SHOWNOACTIVATE);
        self.slide(self.guide.hwnd, (all.left, all.top), (all.left, all.top), (0.0, 1.0), 160.0, Then::Nothing);
    }

    pub(super) unsafe fn hide_guide(&mut self) {
        if self.guide_until.take().is_some() {
            let at = (self.guide.x, self.guide.y);
            self.slide(self.guide.hwnd, at, at, (self.guide.alpha, 0.0), 140.0, Then::Hidden(self.guide.hwnd));
        }
    }
}
