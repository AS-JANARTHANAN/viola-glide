//! The bar itself: the mark, the chip under it and what they say.
use super::*;

impl Ui {
    /// The bar grew or shrank (his words came or went) or was moved: an answer under it makes room, so that they never lie on each other.
    pub(super) unsafe fn follow_bar(&mut self) {
        if self.bub_shown.is_none() || self.bub_near.is_some() {
            return;
        }
        let (x, y, _) = self.bubble_spot();
        if (x, y) != self.bub_at {
            self.bub_at = (x, y);
            let from = (self.bub.x, self.bub.y);
            self.slide(self.bub.hwnd, from, (x, y), (self.bub.alpha, 1.0), 140.0, Then::Nothing);
        }
    }

    pub(super) fn chip_text(&self) -> String {
        if self.cue == ActionCue::Cancelled && self.rest.is_none() {
            return "Stopped".into();
        }
        match self.rest {
            Some(false) if self.mic == Mic::Listening => return "Listening".into(),
            Some(true) => return "Listening".into(),
            Some(false) => return "Ready".into(),
            None => {}
        }
        if !self.title.is_empty() {
            return self.title.clone();
        }
        let goal = self.board.goal.trim();
        if !goal.is_empty() {
            return chars(goal, 90);
        }
        if self.note == "Starting…" {
            return "Connecting…".into();
        }
        if let Some(goal) = self.note.strip_prefix("Starting: ") {
            return chars(goal.trim(), 90);
        }
        self.cue.title().into()
    }

    /// The state dot in the chip, light enough for dark glass.
    pub(super) fn dot_rgb(&self) -> [f32; 3] {
        if self.rest.is_some() {
            return LAVENDER;
        }
        match self.cue {
            ActionCue::Reading | ActionCue::Scrolling => [96.0, 165.0, 250.0],
            ActionCue::Verifying => [45.0, 212.0, 191.0],
            ActionCue::WaitingApproval | ActionCue::Paused => [251.0, 191.0, 36.0],
            ActionCue::Success => [74.0, 222.0, 128.0],
            ActionCue::Failure | ActionCue::Cancelled => [248.0, 113.0, 113.0],
            _ => LAVENDER,
        }
    }

    /// She is busy: the mark turns slowly and the dot breathes.
    pub(super) fn busy(&self) -> bool {
        self.rest.is_none()
            && !matches!(
                self.cue,
                ActionCue::WaitingApproval | ActionCue::Paused | ActionCue::Success | ActionCue::Failure | ActionCue::Cancelled
            )
    }

    /// Starts a cross-fade when the chip's words change; returns (old, new, 0..1, width in pixels).
    pub(super) unsafe fn chip_now(&mut self, now: Instant) -> (String, String, f32, f32) {
        let text = self.chip_text();
        let f = if indic(&text) { self.fonts.chip_in } else { self.fonts.chip };
        let want = (self.sx(24.0 + 8.0 + 30.0) + text_w(self.bar.dc, f, &text)) as f32;
        let want = want.clamp(self.sxf(120.0), self.sxf(CAPTION_W));
        let changed = self.chip_fade.as_ref().is_none_or(|c| c.now != text);
        if changed {
            let (old, w_from) = match &self.chip_fade {
                Some(c) => (c.now.clone(), c.w_from + (c.w_to - c.w_from) * out3(now.duration_since(c.at).as_secs_f32() / 0.22)),
                None => (String::new(), want),
            };
            self.chip_fade = Some(Fading { old, now: text, at: now, w_from, w_to: want });
        } else if let Some(c) = self.chip_fade.as_mut() {
            c.w_to = want;
        }
        let c = self.chip_fade.as_ref().expect("set above");
        let t = now.duration_since(c.at).as_secs_f32();
        let (k, kw) = if self.reduced { (1.0, 1.0) } else { ((t / FADE).clamp(0.0, 1.0), out3(t / 0.22)) };
        (c.old.clone(), c.now.clone(), k, c.w_from + (c.w_to - c.w_from) * kw)
    }

    /// The bar: the mark (or the input box it became), the status chip with the stop button, the second chip and
    /// his words, top to bottom, centred; the window is as tall as what shows.
    pub(super) unsafe fn paint_bar(&mut self) {
        self.bar_paints += 1;
        let sc = self.scale as f32;
        let u = move |v: f64| v as f32 * sc;
        let now = Instant::now();
        let w = self.bar.w;
        let wf = w as f32;
        let cx = wf * 0.5;
        let t_alive = self.born.elapsed().as_secs_f32();
        let (old_txt, new_txt, k_txt, chip_w) = self.chip_now(now);
        let open = self.compose_k(now);

        // where things go
        let head_h = u(MARK_D);
        let head_w = head_h + (u(COMPOSE_W) - head_h) * open;
        let top = u(TOP);
        let head = [cx - head_w * 0.5, top, cx + head_w * 0.5, top + head_h];
        let mut y = head[3] + u(GAP);
        let chip = [cx - chip_w * 0.5, y, cx + chip_w * 0.5, y + u(CHIP_H)];
        y = chip[3];
        let chip2_text = self.chip2.as_ref().map(|c| c.1.clone());
        let chip2 = chip2_text.as_ref().map(|t| {
            let f = if indic(t) { self.fonts.chip_in } else { self.fonts.chip };
            let cw = ((self.sx(46.0) + text_w(self.bar.dc, f, t)) as f32).min(u(CAPTION_W));
            let r = [cx - cw * 0.5, y + u(GAP), cx + cw * 0.5, y + u(GAP + CHIP2_H)];
            y = r[3];
            r
        });
        let said = self.said.clone();
        let said_f = said.as_ref().map(|s| if indic(&s.text) { self.fonts.caption_in } else { self.fonts.caption });
        let said_box = said.as_ref().zip(said_f).map(|(s, f)| {
            let (pad_x, pad_y) = (self.sx(14.0), self.sx(8.0));
            let most = self.sx(CAPTION_W) - 2 * pad_x;
            // live words keep their newest part in view
            let shown = if s.text.chars().count() > 160 {
                format!("…{}", s.text.chars().skip(s.text.chars().count() - 150).collect::<String>())
            } else {
                s.text.clone()
            };
            let tw = (text_w(self.bar.dc, f, &shown) + 2).min(most);
            let line = line_h(self.bar.dc, f);
            let th = wrapped_h(self.bar.dc, f, &shown, tw).clamp(line, line * 3);
            let bw = (tw + 2 * pad_x) as f32;
            let r = [cx - bw * 0.5, y + u(GAP), cx + bw * 0.5, y + u(GAP) + (th + 2 * pad_y) as f32];
            y = r[3];
            (r, shown, tw, th)
        });
        let card = self.stopped.clone().map(|(text, at)| {
            let f = if indic(&text) { self.fonts.caption_in } else { self.fonts.caption };
            let (pad_l, pad_r, pad_y) = (self.sx(34.0), self.sx(30.0), self.sx(9.0));
            let most = self.sx(CAPTION_W) - pad_l - pad_r;
            let tw = (text_w(self.bar.dc, f, &text) + 2).min(most);
            let line = line_h(self.bar.dc, f);
            let th = wrapped_h(self.bar.dc, f, &text, tw).clamp(line, line * 3);
            let bw = (pad_l + tw + pad_r) as f32;
            let r = [cx - bw * 0.5, y + u(GAP), cx + bw * 0.5, y + u(GAP) + (th + 2 * pad_y) as f32];
            y = r[3];
            (r, text, at, f, tw, th, line)
        });
        let used = (y + u(SHADOW)).ceil() as i32;
        if used != self.bar.h {
            self.bar.resize(w, used);
            self.bar_h = used;
        }
        let h = self.bar.h;
        self.bar.buf.fill([0.0; 4]);
        let shadow = u(10.0);

        // his words
        if let (Some((r, shown, tw, th)), Some(s), Some(f)) = (said_box.clone(), &said, said_f) {
            let age = now.duration_since(s.at).as_secs_f32();
            let a = if self.reduced {
                1.0
            } else if s.done {
                (1.0 - (age - 3.9) / 0.5).clamp(0.0, 1.0)
            } else {
                1.0
            };
            let a = a * if self.reduced || s.done { 1.0 } else { (age / 0.15).clamp(0.0, 1.0).max(0.35) };
            draw_glass(&mut self.bar.buf, w, h, r, u(14.0), a, LAVENDER, 0.18, shadow);
            let flags = DT_CENTER | DT_WORDBREAK | DT_END_ELLIPSIS;
            let (l, t) = (cx as i32 - tw / 2, r[1] as i32 + self.sx(8.0));
            self.bar.draw_text_a(f, ON_GLASS, &shown, l, t, tw, th, flags, a);
        }

        // a step the rules refused, until he closes it (or a new task starts)
        let mut card_close = [0.0f32; 3];
        if let Some((r, text, at, f, tw, th, line)) = card.clone() {
            let a = if self.reduced { 1.0 } else { (now.duration_since(at).as_secs_f32() / 0.18).clamp(0.0, 1.0) };
            let (red, wh) = ([248.0, 113.0, 113.0], [255.0f32; 3]);
            draw_glass(&mut self.bar.buf, w, h, r, u(14.0), a, red, 0.6, shadow);
            let (ix, iy) = (r[0] + u(17.0), r[1] + u(9.0) + line as f32 * 0.5);
            draw_disc_aa(&mut self.bar.buf, w, h, ix, iy, u(7.0), [220.0, 38.0, 70.0], a);
            draw_seg_aa(&mut self.bar.buf, w, h, ix - u(3.2), iy, ix + u(3.2), iy, u(0.9), wh, a);
            let (tl, tt) = (r[0] as i32 + self.sx(34.0), r[1] as i32 + self.sx(9.0));
            self.bar.draw_text_a(f, ON_GLASS, &text, tl, tt, tw, th, DT_LEFT | DT_WORDBREAK | DT_END_ELLIPSIS, a);
            card_close = [r[2] - u(15.0), r[1] + u(15.0), u(7.5)];
            let col = if self.hover == Hover::StoppedClose { [220.0, 38.0, 70.0] } else { [72.0, 62.0, 110.0] };
            draw_disc_aa(&mut self.bar.buf, w, h, card_close[0], card_close[1], card_close[2], col, a);
            let (s, lw) = (u(2.6), u(0.75));
            let [bx, by, _] = card_close;
            draw_seg_aa(&mut self.bar.buf, w, h, bx - s, by - s, bx + s, by + s, lw, wh, a);
            draw_seg_aa(&mut self.bar.buf, w, h, bx - s, by + s, bx + s, by - s, lw, wh, a);
        }

        // the second chip: a slow page (dots), or a step that needs his yes (a shield)
        if let (Some(r), Some((kind, text, at))) = (chip2, self.chip2.clone()) {
            let a = if self.reduced { 1.0 } else { (now.duration_since(at).as_secs_f32() / 0.18).clamp(0.0, 1.0) };
            let tint = if kind == "check" { [251.0, 191.0, 36.0] } else { LAVENDER };
            draw_glass(&mut self.bar.buf, w, h, r, (r[3] - r[1]) * 0.5, a, tint, 0.3, shadow);
            let my = (r[1] + r[3]) * 0.5;
            if kind == "check" {
                let (sx, s) = (r[0] + u(17.0), u(5.4));
                let pulse = if self.reduced { 1.0 } else { 0.72 + 0.28 * (t_alive * 3.0).sin().abs() };
                let shield = [
                    (sx - s, my - 0.85 * s),
                    (sx, my - 1.2 * s),
                    (sx + s, my - 0.85 * s),
                    (sx + s, my + 0.15 * s),
                    (sx, my + 1.25 * s),
                    (sx - s, my + 0.15 * s),
                ];
                fill_poly(&mut self.bar.buf, w, h, &shield, tint, a * pulse, false);
                let (lw, ink) = (u(0.65), [48.0, 34.0, 8.0]);
                draw_seg_aa(&mut self.bar.buf, w, h, sx - 0.45 * s, my + 0.02 * s, sx - 0.1 * s, my + 0.42 * s, lw, ink, a);
                draw_seg_aa(&mut self.bar.buf, w, h, sx - 0.1 * s, my + 0.42 * s, sx + 0.5 * s, my - 0.38 * s, lw, ink, a);
            } else {
                for i in 0..3 {
                    let beat = if self.reduced { 0.7 } else { 0.35 + 0.65 * ((t_alive * 5.0 - i as f32 * 0.9).sin() * 0.5 + 0.5) };
                    let dx = r[0] + u(12.0 + i as f64 * 5.0);
                    draw_disc_aa(&mut self.bar.buf, w, h, dx, my, u(1.7), tint, beat * a);
                }
            }
            let f = if indic(&text) { self.fonts.chip_in } else { self.fonts.chip };
            let (l, t) = (r[0] as i32 + self.sx(28.0), r[1] as i32);
            let tw = r[2] as i32 - l - self.sx(10.0);
            self.bar.draw_text_a(f, ON_GLASS_SOFT, &text, l, t, tw, (r[3] - r[1]) as i32, DT_LEFT | DT_VCENTER | DT_END_ELLIPSIS, a);
        }

        // the status chip and its stop button
        let appear = if self.reduced { 1.0 } else { ((t_alive - 0.08) / 0.18).clamp(0.0, 1.0) };
        let alert = match self.cue {
            _ if self.rest.is_some() => None,
            ActionCue::WaitingApproval | ActionCue::Paused => Some([251.0, 191.0, 36.0]),
            ActionCue::Failure => Some([248.0, 113.0, 113.0]),
            _ => None,
        };
        draw_glass(&mut self.bar.buf, w, h, chip, u(CHIP_H * 0.5), appear, alert.unwrap_or(LAVENDER), if alert.is_some() { 0.75 } else { 0.22 }, shadow);
        let my = (chip[1] + chip[3]) * 0.5;
        let dot = self.dot_rgb();
        let breathe = if self.busy() && !self.reduced { 0.55 + 0.45 * (t_alive * 3.2).sin().abs() } else { 1.0 };
        draw_disc_aa(&mut self.bar.buf, w, h, chip[0] + u(15.0), my, u(3.6), dot, breathe * appear);
        let stop = [chip[2] - u(16.0), my, u(11.0)];
        let disc = if self.hover == Hover::Stop { [220.0, 38.0, 70.0] } else { [70.0, 60.0, 104.0] };
        draw_disc_aa(&mut self.bar.buf, w, h, stop[0], stop[1], stop[2], disc, appear);
        let q = u(3.6);
        let white = [255.0, 255.0, 255.0];
        draw_jelly_pill(&mut self.bar.buf, w, h, stop[0] - q, my - q, stop[0] + q, my + q, u(1.4), white, white, appear, white, 0.0);
        let (tl, tt) = (chip[0] as i32 + self.sx(26.0), chip[1] as i32);
        let (tw, th) = ((stop[0] - stop[2]) as i32 - self.sx(8.0) - tl, (chip[3] - chip[1]) as i32);
        let flags = DT_LEFT | DT_VCENTER | DT_END_ELLIPSIS;
        if k_txt < 1.0 && !old_txt.is_empty() {
            let f = if indic(&old_txt) { self.fonts.chip_in } else { self.fonts.chip };
            self.bar.draw_text_a(f, ON_GLASS, &old_txt, tl, tt, tw, th, flags, (1.0 - k_txt) * appear);
        }
        let f = if indic(&new_txt) { self.fonts.chip_in } else { self.fonts.chip };
        self.bar.draw_text_a(f, ON_GLASS, &new_txt, tl, tt, tw, th, flags, k_txt * appear);

        // the mark, or the input box it turns into
        let pop_s = if self.reduced { 1.0 } else { pop(t_alive) };
        let fade_in = if self.reduced { 1.0 } else { (t_alive / 0.1).clamp(0.0, 1.0) };
        let mcy = (head[1] + head[3]) * 0.5;
        let calm = matches!(self.cue, ActionCue::Paused | ActionCue::Cancelled) && self.rest.is_none();
        let hears = self.mic == Mic::Listening && self.compose.is_none();
        let listening = self.rest == Some(true) || hears;
        let ring = if calm {
            [150.0, 146.0, 160.0]
        } else if let Some(a) = alert {
            a
        } else {
            LAVENDER
        };
        let mut send = [0.0, 0.0, 0.0];
        let mut badge = [0.0, 0.0, 0.0];
        let mark;
        if open > 0.001 {
            let focused = self.compose.as_ref().is_some_and(|c| c.focused);
            let rad = head_h * 0.5;
            // focused: the same line, bright
            let (line, line_a) = if focused { (mix3(VIOLET, LAVENDER, open), 0.55 + 0.45 * open) } else { (VIOLET, 0.55) };
            draw_glass(&mut self.bar.buf, w, h, head, rad, fade_in, line, line_a, shadow);
            let m_cx = cx + (head[0] + rad - cx) * open;
            let m_size = u(MARK_D * GLIDE_K) * (1.0 - 0.3 * open);
            draw_mark(&mut self.bar.buf, w, h, &self.glide_big, m_cx, mcy, m_size, 0.0, fade_in, 0.0);
            mark = [m_cx, mcy, m_size * 0.5];
            let a = ((open - 0.5) / 0.5).clamp(0.0, 1.0);
            send = [head[2] - rad, mcy, u(14.0) * (0.4 + 0.6 * open)];
            let text = self.compose.as_ref().map(|c| c.text.clone()).unwrap_or_default();
            let has = !text.trim().is_empty();
            let mic = if has && self.mic != Mic::Listening { Mic::Off } else { self.mic };
            let send_col = if self.hover == Hover::Send && (has || matches!(mic, Mic::Ready | Mic::Deaf)) {
                [140.0, 108.0, 250.0]
            } else if has || matches!(mic, Mic::Ready | Mic::Listening) {
                VIOLET
            } else {
                [72.0, 64.0, 104.0]
            };
            if mic == Mic::Listening {
                // his voice: the disc's halo grows with it
                let k = if self.reduced { 0.4 } else { self.mic_level.max(0.12 + 0.06 * (t_alive * 4.0).sin()) };
                let [x, y, r] = send;
                draw_glow(&mut self.bar.buf, w, h, [x - r, y - r, x + r, y + r], r, u(3.0) + u(5.0) * k, LAVENDER, 0.8 * a);
            }
            draw_disc_aa(&mut self.bar.buf, w, h, send[0], send[1], send[2], send_col, a);
            let (ax, ay, s) = (send[0], send[1], u(5.0));
            let lw = u(1.1);
            match mic {
                Mic::Off => {
                    draw_seg_aa(&mut self.bar.buf, w, h, ax, ay + s, ax, ay - s, lw, white, a);
                    draw_seg_aa(&mut self.bar.buf, w, h, ax - s * 0.8, ay - s * 0.2, ax, ay - s, lw, white, a);
                    draw_seg_aa(&mut self.bar.buf, w, h, ax + s * 0.8, ay - s * 0.2, ax, ay - s, lw, white, a);
                }
                Mic::Ready | Mic::Deaf => {
                    draw_seg_aa(&mut self.bar.buf, w, h, ax, ay - s * 0.75, ax, ay - s * 0.05, u(2.3), white, a);
                    let (r, top) = (s * 0.92, ay - s * 0.12);
                    let arc: Vec<(f32, f32)> = (0..=8).map(|i| (i as f32 / 8.0 * std::f32::consts::PI).sin_cos()).map(|(y, x)| (ax + r * x, top + r * y)).collect();
                    for p in arc.windows(2) {
                        draw_seg_aa(&mut self.bar.buf, w, h, p[0].0, p[0].1, p[1].0, p[1].1, u(0.65), white, a);
                    }
                    draw_seg_aa(&mut self.bar.buf, w, h, ax, top + r, ax, ay + s * 1.2, u(0.65), white, a);
                }
                Mic::Listening => {
                    let q = s * 0.55;
                    for i in -1..=1 {
                        let y = ay + i as f32 * q * 0.7;
                        draw_seg_aa(&mut self.bar.buf, w, h, ax - q, y, ax + q, y, u(1.2), white, a);
                    }
                }
                Mic::Writing => {
                    for i in 0..3 {
                        let k = if self.reduced { 0.8 } else { 0.45 + 0.55 * (t_alive * 6.0 - i as f32 * 0.9).sin().max(0.0) };
                        draw_disc_aa(&mut self.bar.buf, w, h, ax + (i as f32 - 1.0) * s * 0.85, ay, u(1.5), white, a * k);
                    }
                }
            }
            let f = if indic(&text) { self.fonts.input_in } else { self.fonts.input };
            let tl = (head[0] + rad * 2.0 + u(2.0)) as i32;
            let tr = (send[0] - send[2]) as i32 - self.sx(10.0);
            let (tt, th) = (head[1] as i32, head_h as i32);
            if has {
                let wide = text_w(self.bar.dc, f, &text);
                let fits = wide <= tr - tl;
                let flags = if fits { DT_LEFT } else { DT_RIGHT } | DT_VCENTER;
                self.bar.draw_text_a(f, ON_GLASS, &text, tl, tt, tr - tl, th, flags, a);
                if focused && (t_alive * 1.9).fract() < 0.55 {
                    let caret = (tl + wide.min(tr - tl)) as f32 + u(1.5);
                    let ch = u(9.0);
                    draw_seg_aa(&mut self.bar.buf, w, h, caret, mcy - ch, caret, mcy + ch, u(0.6), LAVENDER, a);
                }
            } else {
                let hint = match mic {
                    Mic::Listening => "Listening",
                    Mic::Writing => "Writing it down",
                    _ => "Tell Viola what to do",
                };
                self.bar.draw_text_a(f, ON_GLASS_SOFT, hint, tl, tt, tr - tl, th, DT_LEFT | DT_VCENTER | DT_END_ELLIPSIS, a);
                if focused && !matches!(mic, Mic::Listening | Mic::Writing) && (t_alive * 1.9).fract() < 0.55 {
                    let ch = u(9.0);
                    let x = tl as f32 - u(1.0);
                    draw_seg_aa(&mut self.bar.buf, w, h, x, mcy - ch, x, mcy + ch, u(0.6), LAVENDER, a);
                }
            }
            if self.badge_shows() && open > 0.99 {
                badge = [head[2] - u(3.0), head[1] + u(3.0), u(8.0)];
            }
        } else {
            let breathe = if self.reduced { 1.0 } else { 1.0 + 0.025 * (t_alive * 1.6).sin() };
            let r = head_h * 0.5 * pop_s * breathe;
            let disc = [cx - r, mcy - r, cx + r, mcy + r];
            // listening: only the line itself brightens, nothing glows outside it
            let ring_a = if hears { 0.6 + 0.4 * self.mic_level } else if listening && !self.reduced { 0.55 + 0.45 * (t_alive * 4.0).sin().abs() } else { 0.7 };
            draw_glass(&mut self.bar.buf, w, h, disc, r, fade_in, ring, ring_a, shadow);
            // Glide glides while she works: a slow tilt and lift, not a spin (a wing turning round reads as a propeller)
            let (turn, lift) = if self.busy() && !self.reduced {
                let k = (t_alive * 2.1).sin();
                (0.12 * k, u(1.6) * k)
            } else {
                (0.0, 0.0)
            };
            let size = u(MARK_D * GLIDE_K) * pop_s * breathe;
            draw_mark(&mut self.bar.buf, w, h, &self.glide_big, cx, mcy - lift, size, turn, fade_in, if calm { 0.85 } else { 0.0 });
            mark = [cx, mcy, r];
            if self.badge_shows() {
                badge = [disc[2] - u(4.0), disc[1] + u(4.0), u(8.0)];
            }
        }
        if badge[2] > 0.0 {
            let on = matches!(self.hover, Hover::MarkClose | Hover::ComposeClose);
            let col = if on { [220.0, 38.0, 70.0] } else { [58.0, 50.0, 88.0] };
            draw_disc_aa(&mut self.bar.buf, w, h, badge[0], badge[1], badge[2], col, 1.0);
            let (s, lw) = (u(2.8), u(0.75));
            draw_seg_aa(&mut self.bar.buf, w, h, badge[0] - s, badge[1] - s, badge[0] + s, badge[1] + s, lw, white, 1.0);
            draw_seg_aa(&mut self.bar.buf, w, h, badge[0] - s, badge[1] + s, badge[0] + s, badge[1] - s, lw, white, 1.0);
        }

        self.lay = Lay { head, mark, badge, send, chip, stop, card_close, used: y };
        let mut hot = vec![chip, head];
        hot.extend(chip2);
        hot.extend(card.as_ref().map(|c| c.0));
        hot.extend(said_box.map(|b| b.0));
        if badge[2] > 0.0 {
            hot.push([badge[0] - badge[2], badge[1] - badge[2], badge[0] + badge[2], badge[1] + badge[2]]);
        }
        if let Ok(mut spots) = self.hot.lock() {
            *spots = hot
                .iter()
                .map(|r| RECT { left: r[0] as i32, top: r[1] as i32, right: r[2].ceil() as i32, bottom: r[3].ceil() as i32 })
                .collect();
        }
        self.bar.commit();
    }
}
