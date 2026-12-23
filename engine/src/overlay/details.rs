//! The card with the task, its steps and the list of tasks; and the tab at the side of the screen.
use super::*;

pub(super) fn open_app() {
    // A local desktop is a native WPF process. Only fall back to the legacy web app when absent.
    if let Ok(exe) = std::env::current_exe() {
        let desktop = exe.with_file_name("ViolaDesktop.exe");
        if desktop.is_file()
            && std::process::Command::new(desktop)
                .arg("--activity")
                .spawn()
                .is_ok()
        {
            return;
        }
    }
    for h in win::windows_of("msedge") {
        if win::title_of(h).trim() == "Viola" && win::force_front(h) {
            return;
        }
    }
    let url = "http://127.0.0.1:47617/#/tasks";
    let up = std::net::TcpStream::connect_timeout(
        &"127.0.0.1:47617".parse().expect("address"),
        Duration::from_millis(500),
    )
    .is_ok();
    if !up {
        eprintln!("  open app: Viola Desktop isn't serving the app (start Viola from the tray)");
        return;
    }
    let edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe";
    if std::path::Path::new(edge).exists() {
        let _ = std::process::Command::new(edge)
            .arg(format!("--app={url}"))
            .arg("--window-size=1100,800")
            .spawn();
    } else {
        let _ = win::shell_open(url);
    }
}

impl Ui {
    pub(super) unsafe fn paint_tab(&mut self) {
        let w = self.tab.w;
        let h = self.tab.h;
        draw_card(&mut self.tab.buf, w, h, 1.5, 1.5, w as f32 * 0.5, Some(c_rgb(ACCENT)));
        let gx = w as f32 * 0.5;
        let gy0 = self.sxf(18.0);
        let gy1 = h as f32 - gy0;
        let lw = self.sxf(2.0);
        draw_seg_aa(
            &mut self.tab.buf,
            w,
            h,
            gx,
            gy0,
            gx,
            gy1,
            lw,
            c_rgb(ACCENT),
            0.95,
        );
        self.tab.commit();
    }

    pub(super) unsafe fn on_open_button(&self, x: i32, y: i32) -> bool {
        let (l, t, r, b) = self.open_button_rect();
        x >= l && x < r && y >= t && y < b
    }

    pub(super) unsafe fn open_button_rect(&self) -> (i32, i32, i32, i32) {
        let dc = CreateCompatibleDC(None);
        let (bw, bh) = button_size(dc, self.fonts.button, self.scale);
        let _ = DeleteDC(dc);
        let right = self.det_w - self.sx(CARD_PAD + 16.0);
        let bottom = self.det_h - self.sx(CARD_PAD + 14.0);
        (right - bw, bottom - bh, right, bottom)
    }

    pub(super) unsafe fn paint_det(&mut self, draw: bool) -> i32 {
        let w = self.det_w;
        if draw {
            let rad = self.sxf(24.0);
            self.det.resize(w, self.det_h);
            let (margin, shadow) = (self.sxf(CARD_PAD), self.sxf(SHADOW + 4.0));
            draw_card(&mut self.det.buf, w, self.det_h, margin, shadow, rad, None);
        }
        let mdc = if draw {
            self.det.dc
        } else {
            CreateCompatibleDC(None)
        };

        let b = self.board.clone();
        let pad = self.sx(CARD_PAD + 22.0);
        let usable = w - 2 * pad;
        let mut y = self.sx(CARD_PAD + 18.0);
        let mon = monitor_work_at(self.x, self.y);
        let max_h = (mon.bottom - mon.top - self.bar_h - self.sx(32.0)).max(self.sx(180.0));
        let compact = max_h < self.sx(480.0);
        let caption_h = line_h(mdc, self.fonts.small_bold) + self.sx(5.0);
        let line = line_h(mdc, self.fonts.goal);
        let goal = if b.goal.is_empty() {
            "Waiting for a task".to_string()
        } else {
            chars(
                &b.goal.split_whitespace().collect::<Vec<_>>().join(" "),
                120,
            )
        };
        let gh = wrapped_h(mdc, self.fonts.goal, &goal, usable)
            .min(line * if compact { 1 } else { 2 })
            + self.sx(3.0);
        if draw {
            self.det.draw_text(
                self.fonts.small_bold,
                0x6D4FE0,
                "GLIDE  ·  ON YOUR LAPTOP",
                pad,
                y,
                usable,
                caption_h,
                DT_LEFT,
            );
            self.det.draw_text(
                self.fonts.goal,
                INK,
                &goal,
                pad,
                y + caption_h,
                usable,
                gh,
                if compact {
                    DT_LEFT | DT_END_ELLIPSIS
                } else {
                    DT_LEFT | DT_WORDBREAK | DT_END_ELLIPSIS
                },
            );
        }
        y += caption_h + gh + self.sx(12.0);
        let (status, tone) = match self.cue {
            _ if self.rest.is_some() => ("Glide on, screen shared", 0x5B3FD0),
            ActionCue::Failure => ("Action failed", 0xB0204A),
            ActionCue::Cancelled => ("Stopped", 0x9F1239),
            ActionCue::Success => ("Complete", 0x15703A),
            _ if b.waiting.is_some() || self.cue == ActionCue::WaitingApproval => {
                ("Waiting for your OK", 0x92400E)
            }
            ActionCue::Paused => ("Paused", 0x92400E),
            _ => (self.cue.title(), 0x5B3FD0),
        };
        let note = b.waiting.as_deref().unwrap_or(&self.note);
        let detail = if note.is_empty() {
            self.mood.label()
        } else {
            note
        };
        let band_h = caption_h + line_h(mdc, self.fonts.row) + self.sx(23.0);
        if draw {
            let inset = self.sxf(CARD_PAD + 14.0);
            let r = self.sxf(14.0);
            draw_jelly_pill(
                &mut self.det.buf,
                w,
                self.det_h,
                inset,
                y as f32,
                w as f32 - inset,
                (y + band_h) as f32,
                r,
                [241., 237., 254.],
                [236., 231., 252.],
                1.0,
                [214., 204., 244.],
                0.8,
            );
            let tx = pad + self.sx(8.0);
            let cy = y + self.sx(10.0);
            self.det.draw_text(
                self.fonts.small_bold,
                tone,
                status,
                tx,
                cy,
                usable,
                caption_h,
                DT_LEFT,
            );
            self.det.draw_text(
                self.fonts.row,
                INK,
                detail,
                tx,
                cy + caption_h,
                w - 2 * tx,
                band_h - caption_h,
                DT_LEFT | DT_END_ELLIPSIS,
            );
        }
        y += band_h + self.sx(14.0);
        let row_h =
            (line_h(mdc, self.fonts.row).max(line_h(mdc, self.fonts.dot)) + 9).max(self.sx(25.0));
        let footer = button_size(mdc, self.fonts.button, self.scale).1 + self.sx(30.0);
        let slots = ((max_h - y - footer - 2 * caption_h) / row_h).clamp(0, 8) as usize;
        let take_tasks = b.tasks.len().min(slots.div_ceil(2)).min(4);
        let take_steps = b.steps.len().min(slots.saturating_sub(take_tasks)).min(4);
        if take_steps > 0 {
            if draw {
                self.det.draw_text(
                    self.fonts.small_bold,
                    0x5F5878,
                    "RECENT STEPS",
                    pad,
                    y,
                    usable,
                    caption_h,
                    DT_LEFT,
                );
            }
            y += caption_h;
            for step in b.steps.iter().rev().take(take_steps).rev() {
                y = self.row(mdc, draw, y, 0x8E6CF4, step, 0x2A2538);
            }
            y += self.sx(6.0);
        }
        if take_tasks > 0 {
            if draw {
                self.det.draw_text(
                    self.fonts.small_bold,
                    0x5F5878,
                    &format!("TASKS   ({})", b.tasks.len()),
                    pad,
                    y,
                    usable,
                    caption_h,
                    DT_LEFT,
                );
            }
            y += caption_h;
            for t in b.tasks.iter().take(take_tasks) {
                let (dot, state) = match t.state.as_str() {
                    "running" => (0x2C86C9, "Running"),
                    "done" => (0x15803D, "Done"),
                    "failed" => (0xC22750, "Failed"),
                    "queued" => (0x8E6CF4, "Queued"),
                    "paused" => (0xB45309, "Paused"),
                    _ => (0x6B6482, t.state.as_str()),
                };
                let timer = match (t.state.as_str(), t.started) {
                    ("running", Some(s)) => format!("  {}s", s.elapsed().as_secs()),
                    _ => String::new(),
                };
                let urgent = if t.urgent { "Priority  /  " } else { "" };
                y = self.row(
                    mdc,
                    draw,
                    y,
                    dot,
                    &format!("{urgent}{state}{timer}   /   {}", t.label),
                    0x2A2538,
                );
            }
        }
        y += self.sx(10.0);
        let (bw, bh) = button_size(mdc, self.fonts.button, self.scale);
        if draw {
            let right = (w - self.sx(CARD_PAD + 16.0)) as f32;
            let btn_l = right - bw as f32;
            let btn_t = y as f32;
            let btn_b = (y + bh) as f32;
            self.det.draw_text(
                self.fonts.small_bold,
                0x5F5878,
                "Esc twice to stop Glide",
                pad,
                y + (bh - line_h(mdc, self.fonts.small_bold)) / 2,
                w - bw - pad * 2,
                bh,
                DT_LEFT,
            );
            draw_jelly_pill(
                &mut self.det.buf,
                w,
                self.det_h,
                btn_l,
                btn_t,
                right,
                btn_b,
                bh as f32 * 0.5,
                [112.0, 78.0, 236.0],
                [95.0, 53.0, 229.0],
                1.0,
                [95.0, 53.0, 229.0],
                0.6,
            );
            self.det.draw_text(
                self.fonts.button,
                0xFFFFFF,
                "Open in Viola app  ↗",
                btn_l.round() as i32 + self.sx(14.0),
                y + (bh - line_h(self.det.dc, self.fonts.button)) / 2,
                bw,
                bh,
                DT_LEFT,
            );
            if self.wobble.is_none() {
                self.det.commit();
            }
        }
        y += bh;
        if !draw {
            let _ = DeleteDC(mdc);
        }
        y + self.sx(CARD_PAD + 14.0)
    }

    pub(super) unsafe fn row(&mut self, dc: HDC, draw: bool, y: i32, dot: u32, s: &str, fg: u32) -> i32 {
        let y = y + 1;
        let dh = line_h(dc, self.fonts.dot) + 6;
        let th = line_h(dc, self.fonts.row) + 6;
        let rh = dh.max(th).max(self.sx(25.0) - 2);
        if draw {
            let cx = self.sxf(CARD_PAD + 24.0);
            let cy = y as f32 + rh as f32 * 0.5 + 1.0;
            let dr = self.sxf(3.6);
            draw_disc_aa(
                &mut self.det.buf,
                self.det_w,
                self.det_h,
                cx,
                cy,
                dr,
                c_rgb(dot),
                0.96,
            );
            let tx = self.sx(CARD_PAD + 38.0);
            self.det.draw_text(
                self.fonts.row,
                fg,
                &chars(s, 70),
                tx,
                y + (rh - th) / 2 + 2,
                self.det_w - tx - self.sx(CARD_PAD + 18.0),
                th,
                DT_LEFT | DT_END_ELLIPSIS,
            );
        }
        y + rh + 1
    }

    pub(super) unsafe fn render_details(&mut self) {
        let h = self.paint_det(false);
        if h != self.det_h {
            self.det_h = h;
        }
        self.place_details();
        let _ = self.paint_det(true);
    }

    pub(super) unsafe fn place_details(&mut self) {
        if self.det_open {
            let r = rect_of(self.bar.hwnd);
            let mw = monitor_work_at(r.left + self.bar_w / 2, r.top);
            let (dx, dy) = clamp_drawer_rect(
                r.left + (self.bar_w - self.det_w) / 2,
                r.top,
                self.det_w,
                self.lay.used as i32,
                self.det_h,
                self.sx(8.0 - CARD_PAD),
                mw,
            );
            self.det.x = dx;
            self.det.y = dy;
            self.det.present();
        }
    }

    /// The card grows out of the pill like jelly and wobbles until it rests; closing squeezes it back in.
    pub(super) unsafe fn toggle_details(&mut self) {
        self.det_open = !self.det_open;
        if self.det_open {
            self.det_h = self.paint_det(false);
            self.det.alpha = 1.0;
        }
        self.pace.0 = true;
        self.wobble = (!self.reduced).then(|| Wobble {
            start: Instant::now(),
            opening: self.det_open,
        });
        if !self.det_open {
            if self.reduced {
                let _ = ShowWindow(self.det.hwnd, SW_HIDE);
            }
            return;
        }
        let r = rect_of(self.bar.hwnd);
        let mw = monitor_work_at(r.left + self.bar_w / 2, r.top);
        let (dx, dy) = clamp_drawer_rect(
            r.left + (self.bar_w - self.det_w) / 2,
            r.top,
            self.det_w,
            self.lay.used as i32,
            self.det_h,
            self.sx(8.0 - CARD_PAD),
            mw,
        );
        self.det.x = dx;
        self.det.y = dy;
        let _ = self.paint_det(true);
        if let Some(w) = self.wobble {
            self.bend_card(&w, 0.0);
        }
        let _ = SetWindowPos(
            self.det.hwnd,
            Some(HWND_TOPMOST),
            dx,
            dy,
            self.det_w,
            self.det_h,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        );
    }

    pub(super) unsafe fn bend_card(&mut self, w: &Wobble, t: f32) {
        let pad = self.sxf(CARD_PAD);
        let below = self.det.y + self.det_h / 2 > self.bar.y;
        let from = if below { pad } else { self.det_h as f32 - pad };
        let tall = self.sxf(CHIP_H) / (self.det_h as f32 - 2.0 * pad);
        let opening = w.opening;
        self.det.commit_bent(
            from,
            |v| Wobble::width(opening, t, v),
            |u| Wobble::height(opening, t, u, tall),
            Wobble::fade(opening, t),
        );
    }

    /// One frame of the wobble; true while it goes on.
    pub(super) unsafe fn step_wobble(&mut self) -> bool {
        let Some(w) = self.wobble else {
            return false;
        };
        let t = w.start.elapsed().as_secs_f32();
        if t < if w.opening { WOBBLE_OPEN } else { WOBBLE_CLOSE } {
            self.bend_card(&w, t);
            return true;
        }
        if w.opening {
            self.wobble = None;
            self.det.commit();
        } else {
            let _ = ShowWindow(self.det.hwnd, SW_HIDE);
            if t >= WOBBLE_CLOSE + 0.45 {
                self.wobble = None; // the pill has swallowed the card and is calm again
            }
        }
        true
    }

    pub(super) unsafe fn dock(&mut self, side: Side) {
        if self.det_open {
            self.toggle_details();
        }
        self.docked = Some(side);
        let mw = self.mon_work;
        let pad = self.sx(24.0);
        self.x = self
            .x
            .min((mw.right - self.bar_w - pad).max(mw.left))
            .max(mw.left + pad);
        let out = if side == Side::Left {
            mw.left - self.bar_w
        } else {
            mw.right
        };
        let r = rect_of(self.bar.hwnd);
        let ms = if self.reduced { 0.0 } else { 210.0 };
        self.slide(
            self.bar.hwnd,
            (r.left, r.top),
            (out, r.top),
            (self.bar.alpha, 0.0),
            ms,
            Then::Docked(side),
        );
    }

    pub(super) unsafe fn undock(&mut self) {
        let Some(side) = self.docked.take() else {
            return;
        };
        let _ = ShowWindow(self.tab.hwnd, SW_HIDE);
        let _ = ShowWindow(self.bar.hwnd, SW_SHOWNOACTIVATE);
        let mw = self.mon_work;
        let start_x = if side == Side::Left {
            mw.left - self.bar_w
        } else {
            mw.right
        };
        let ms = if self.reduced { 0.0 } else { 240.0 };
        self.slide(
            self.bar.hwnd,
            (start_x, self.y),
            (self.x, self.y),
            (0.0, 1.0),
            ms,
            Then::Nothing,
        );
    }
}
