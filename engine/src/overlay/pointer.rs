//! The user's pointer and keys on the bar: what is under it and what a press does.
use super::*;

impl Ui {
    pub(super) unsafe fn handle(&mut self, h: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> Option<LRESULT> {
        let (mx, my) = (
            (lp.0 & 0xFFFF) as i16 as i32,
            ((lp.0 >> 16) & 0xFFFF) as i16 as i32,
        );
        match msg {
            WM_TIMER | WM_APP if h == self.bar.hwnd => {
                if !self.pace.0 {
                    self.tick(); // while something moves, the loop in `ui_thread` does it
                }
                Some(LRESULT(0))
            }
            WM_PAINT => {
                let mut ps = PAINTSTRUCT::default();
                let _ = BeginPaint(h, &mut ps);
                let _ = EndPaint(h, &ps);
                Some(LRESULT(0))
            }
            WM_SETCURSOR => {
                let mut p = POINT::default();
                let _ = GetCursorPos(&mut p);
                let r = rect_of(h);
                let (x, y) = (p.x - r.left, p.y - r.top);
                let cursor = if h == self.bar.hwnd {
                    match self.hit(x, y) {
                        Hover::Compose => IDC_IBEAM,
                        Hover::None => IDC_ARROW,
                        _ => IDC_HAND,
                    }
                } else if h == self.tab.hwnd
                    || (h == self.det.hwnd && self.on_open_button(x, y))
                    || (h == self.bub.hwnd && self.bub_hit(x, y).is_some())
                {
                    IDC_HAND
                } else {
                    IDC_ARROW
                };
                SetCursor(LoadCursorW(None, cursor).ok());
                Some(LRESULT(1))
            }
            WM_MOUSEMOVE if h == self.bar.hwnd => {
                if self.dragging {
                    let mut p = POINT::default();
                    let _ = GetCursorPos(&mut p);
                    let far = (p.x - self.ox - self.x).abs() + (p.y - self.oy - self.y).abs();
                    if !self.moved && far < self.sx(5.0) {
                        return Some(LRESULT(0)); // a click with a slightly moving hand
                    }
                    self.moved = true;
                    self.mon_work = monitor_work_at(p.x, p.y);
                    self.x = p.x - self.ox;
                    self.y = (p.y - self.oy).clamp(
                        self.mon_work.top - self.sx(TOP),
                        (self.mon_work.bottom - self.bar_h).max(self.mon_work.top),
                    );
                    self.bar.set_pos_alpha(self.x, self.y, self.bar.alpha);
                    if self.det_open {
                        self.place_details();
                    }
                } else {
                    let now = self.hit(mx, my);
                    if now != self.hover {
                        self.hover = now;
                        self.bar_dirty = true;
                        self.paint_bar();
                    }
                    let mut t = TRACKMOUSEEVENT {
                        cbSize: std::mem::size_of::<TRACKMOUSEEVENT>() as u32,
                        dwFlags: TME_LEAVE,
                        hwndTrack: self.bar.hwnd,
                        dwHoverTime: 0,
                    };
                    let _ = TrackMouseEvent(&mut t);
                }
                Some(LRESULT(0))
            }
            WM_MOUSELEAVE if h == self.bar.hwnd => {
                if self.hover != Hover::None {
                    self.hover = Hover::None;
                    self.bar_dirty = true;
                    self.paint_bar();
                }
                Some(LRESULT(0))
            }
            WM_LBUTTONDOWN if h == self.bar.hwnd => {
                let at = self.hit(mx, my);
                self.pressed = at;
                match at {
                    Hover::Stop | Hover::MarkClose => {
                        (self.on_stop)();
                        self.cue = ActionCue::Cancelled;
                        self.mood = vee::Mood::Cancelled;
                        self.mood_at = Instant::now();
                        self.paint_bar();
                        self.close();
                    }
                    Hover::Mark | Hover::Chip => {
                        let mut p = POINT::default();
                        let _ = GetCursorPos(&mut p);
                        let r = rect_of(self.bar.hwnd);
                        self.ox = p.x - r.left;
                        self.oy = p.y - r.top;
                        self.moved = false;
                        self.dragging = true;
                        SetCapture(self.bar.hwnd);
                    }
                    Hover::Compose => self.focus_compose(),
                    Hover::ComposeClose => self.close_compose(true),
                    Hover::Send => self.press_send(),
                    Hover::StoppedClose => {
                        self.stopped = None;
                        self.bar_dirty = true;
                        self.paint_bar();
                    }
                    Hover::None => {}
                }
                Some(LRESULT(0))
            }
            WM_LBUTTONUP if h == self.bar.hwnd => {
                if self.dragging {
                    self.dragging = false;
                    let _ = ReleaseCapture();
                    if !self.moved {
                        match self.pressed {
                            Hover::Mark => self.open_compose(String::new()),
                            Hover::Chip if self.rest.is_some() && self.mic == Mic::Listening => self.open_compose(String::new()),
                            Hover::Chip => self.toggle_details(),
                            _ => {}
                        }
                    } else {
                        self.mon_work = monitor_work_at(self.x + self.bar_w / 2, self.y);
                        self.place_details();
                        let dock_margin = self.sx(24.0);
                        let (seen_l, seen_r) = (self.x + self.lay.chip[0] as i32, self.x + self.lay.chip[2] as i32);
                        if seen_l < self.mon_work.left + dock_margin {
                            self.dock(Side::Left);
                        } else if seen_r > self.mon_work.right - dock_margin {
                            self.dock(Side::Right);
                        }
                    }
                }
                Some(LRESULT(0))
            }
            WM_CHAR if h == self.bar.hwnd => {
                self.typed(wp.0 as u16);
                Some(LRESULT(0))
            }
            WM_SETFOCUS if h == self.bar.hwnd => {
                if let Some(c) = self.compose.as_mut().filter(|c| !c.closing) {
                    c.focused = true;
                    self.bar_dirty = true;
                    self.typing.store(true, Ordering::SeqCst);
                }
                Some(LRESULT(0))
            }
            WM_KILLFOCUS if h == self.bar.hwnd => {
                let empty = match self.compose.as_mut().filter(|c| !c.closing) {
                    Some(c) => {
                        c.focused = false;
                        self.bar_dirty = true;
                        c.text.trim().is_empty() && !matches!(self.mic, Mic::Listening | Mic::Writing)
                    }
                    None => false,
                };
                if empty {
                    self.typing.store(false, Ordering::SeqCst);
                    self.close_compose(false); // he clicked away from an empty box: it goes back to the mark
                }
                Some(LRESULT(0))
            }
            WM_MOUSEMOVE if h == self.bub.hwnd => {
                let now = self.bub_hit(mx, my);
                if now != self.bub_hover {
                    self.bub_hover = now;
                    self.paint_bubble();
                    self.show_spot(now);
                }
                let mut t = TRACKMOUSEEVENT {
                    cbSize: std::mem::size_of::<TRACKMOUSEEVENT>() as u32,
                    dwFlags: TME_LEAVE,
                    hwndTrack: self.bub.hwnd,
                    dwHoverTime: 0,
                };
                let _ = TrackMouseEvent(&mut t);
                Some(LRESULT(0))
            }
            WM_MOUSELEAVE if h == self.bub.hwnd => {
                if self.bub_hover.take().is_some() {
                    self.paint_bubble();
                }
                Some(LRESULT(0))
            }
            WM_LBUTTONDOWN if h == self.bub.hwnd => {
                let mut p = POINT::default();
                let _ = GetCursorPos(&mut p);
                // only his own press answers: Windows marks Viola's clicks injected, and the hook saw which this was
                let real = crate::hooks::real_press_near(p.x, p.y, Duration::from_millis(400));
                self.press_bubble(self.bub_hit(mx, my), real);
                Some(LRESULT(0))
            }
            WM_LBUTTONUP if h == self.tab.hwnd => {
                self.undock();
                Some(LRESULT(0))
            }
            WM_LBUTTONUP if h == self.det.hwnd => {
                if self.on_open_button(mx, my) {
                    open_app();
                }
                Some(LRESULT(0))
            }
            _ => None,
        }
    }

    /// What is under (x, y) in the bar window. The close badges only count while they show.
    pub(super) fn hit(&self, x: i32, y: i32) -> Hover {
        let (px, py) = (x as f32 + 0.5, y as f32 + 0.5);
        let l = &self.lay;
        let inside = |r: [f32; 4]| px >= r[0] && px < r[2] && py >= r[1] && py < r[3];
        let near = |c: [f32; 3], extra: f32| c[2] > 0.0 && (px - c[0]).hypot(py - c[1]) <= c[2] + extra;
        let badge = self.badge_shows();
        if near(l.card_close, 4.0) {
            return Hover::StoppedClose;
        }
        if self.compose.as_ref().is_some_and(|c| !c.closing) {
            if badge && near(l.badge, 3.0) {
                return Hover::ComposeClose;
            }
            if near(l.send, 2.0) {
                return Hover::Send;
            }
            if inside(l.head) {
                return Hover::Compose;
            }
        } else if self.compose.is_none() {
            if badge && near(l.badge, 3.0) {
                return Hover::MarkClose;
            }
            if near(l.mark, 3.0) {
                return Hover::Mark;
            }
        }
        if near(l.stop, 4.0) {
            Hover::Stop
        } else if inside(l.chip) {
            Hover::Chip
        } else {
            Hover::None
        }
    }

    /// The small close badge shows while the pointer is on the mark or the box.
    pub(super) fn badge_shows(&self) -> bool {
        matches!(
            self.hover,
            Hover::Mark | Hover::MarkClose | Hover::Compose | Hover::ComposeClose | Hover::Send
        )
    }
}
