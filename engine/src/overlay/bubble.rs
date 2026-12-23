//! Her reply next to her cursor, and a question with its answer buttons.
use super::*;

impl Ui {
    /// Her words in a bubble sized to them, next to what she is pointing at. `done`: final, fades after a while
    /// (a question she waits on stays until it is answered).
    pub(super) unsafe fn show_bubble(&mut self, text: &str, done: bool, from_board: bool) {
        let text = text.split_whitespace().collect::<Vec<_>>().join(" ");
        if text.is_empty() {
            return self.hide_bubble();
        }
        let first = self.bub_shown.is_none();
        let now = Instant::now();
        let n = text.chars().count() as f32;
        let stays = from_board || self.ask.is_some(); // a question stays until it is answered or taken away
        self.bub_until = (done && !stays).then(|| now + Duration::from_secs_f32((3.0 + n * 0.055).clamp(4.0, 14.0)));
        self.bub_from_board = from_board;
        self.bub_shown = Some(Caption { text, done, at: now });
        self.paint_bubble();
        let (x, y) = self.bub_at;
        if first {
            self.bub.x = x;
            self.bub.y = y + self.sx(8.0);
            self.bub.alpha = 0.0;
            self.bub.present();
            let _ = SetWindowPos(
                self.bub.hwnd,
                Some(HWND_TOPMOST),
                self.bub.x,
                self.bub.y,
                self.bub.w,
                self.bub.h,
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            );
            self.slide(self.bub.hwnd, (x, y + self.sx(8.0)), (x, y), (0.0, 1.0), 170.0, Then::Nothing);
        } else {
            self.anims.retain(|a| a.hwnd != self.bub.hwnd);
            self.bub.set_pos_alpha(x, y, 1.0);
        }
        self.bub_clickable();
    }

    pub(super) unsafe fn hide_bubble(&mut self) {
        self.ask = None;
        self.bub_hover = None;
        self.bub_near = None;
        self.bub_clickable();
        if self.bub_shown.take().is_none() {
            return;
        }
        self.bub_until = None;
        self.bub_from_board = false;
        let (x, y) = (self.bub.x, self.bub.y);
        self.slide(self.bub.hwnd, (x, y), (x, y + self.sx(4.0)), (self.bub.alpha, 0.0), 160.0, Then::Hidden(self.bub.hwnd));
    }

    /// Her bubble takes clicks only while it has answer buttons; otherwise clicks go through it to his window.
    pub(super) unsafe fn bub_clickable(&mut self) {
        let on = self.ask.is_some() && self.bub_shown.is_some();
        let ex = GetWindowLongPtrW(self.bub.hwnd, GWL_EXSTYLE);
        let t = WS_EX_TRANSPARENT.0 as isize;
        let want = if on { ex & !t } else { ex | t };
        if want != ex {
            SetWindowLongPtrW(self.bub.hwnd, GWL_EXSTYLE, want);
        }
        let sh = self.sx(SHADOW);
        let (x, y) = self.bub_at;
        let body = RECT { left: x + sh, top: y + sh, right: x + self.bub.w - sh, bottom: y + self.bub.h - sh };
        if let Ok(mut b) = self.bub_hot.lock() {
            *b = on.then_some(body);
        }
    }

    /// What is under (x, y) in her bubble window: an answer button, or its close badge (usize::MAX).
    pub(super) fn bub_hit(&self, x: i32, y: i32) -> Option<usize> {
        let a = self.ask.as_ref()?;
        let (px, py) = (x as f32 + 0.5, y as f32 + 0.5);
        if a.close[2] > 0.0 && (px - a.close[0]).hypot(py - a.close[1]) <= a.close[2] + 3.0 {
            return Some(usize::MAX);
        }
        a.buttons.iter().position(|b| px >= b[0] && px < b[2] && py >= b[1] && py < b[3])
    }

    /// A press in her bubble. An answer counts only when it is his own press (`real`): Viola can't answer
    /// for him. The close badge just puts the question away (he can still answer by voice or typing).
    pub(super) unsafe fn press_bubble(&mut self, at: Option<usize>, real: bool) {
        match at {
            Some(usize::MAX) => self.hide_bubble(),
            Some(i) if real => {
                if let Some(a) = self.ask.take() {
                    if let Some(choice) = a.choices.get(i) {
                        (self.on_answer)(a.id.clone(), i, choice.clone());
                    }
                }
                self.hide_bubble();
            }
            _ => {}
        }
    }

    /// Hovering an answer that is a place on the screen: her cursor shows where it is.
    pub(super) unsafe fn show_spot(&mut self, at: Option<usize>) {
        let Some(r) = at.and_then(|i| self.ask.as_ref()?.spots.get(i).copied().flatten()) else {
            return;
        };
        if let Some(p) = &mut self.pointer {
            let (x, y) = ((r.left + r.right) as f64 / 2.0, (r.top + r.bottom) as f64 / 2.0);
            let dist = ((x - p.x).powi(2) + (y - p.y).powi(2)).sqrt();
            p.fly(x, y, flight_duration(dist, self.scale, self.reduced).as_secs_f64() * 1000.0);
        }
    }

    /// Glass sized to the text (up to BUBBLE_W wide, then it wraps), her small mark at the start. A question adds
    /// its answer buttons under the words (the first is the main one) and a close badge; a tail points at what
    /// it is about.
    pub(super) unsafe fn paint_bubble(&mut self) {
        let Some(cap) = self.bub_shown.clone() else {
            return;
        };
        let f = if indic(&cap.text) { self.fonts.caption_in } else { self.fonts.caption };
        let asking = self.ask.is_some();
        let (sh, pad_l, pad_v) = (self.sx(SHADOW), self.sx(36.0), self.sx(10.0));
        let pad_r = self.sx(if asking { 30.0 } else { 14.0 });
        let most = self.sx(BUBBLE_W) - pad_l - pad_r;
        let one = text_w(self.bub.dc, f, &cap.text) + 2;
        let line = line_h(self.bub.dc, f);
        // the answer buttons, in rows under the words
        let (btn_h, gap) = (self.sx(28.0), self.sx(8.0));
        let labels: Vec<String> = self.ask.as_ref().map(|a| a.choices.clone()).unwrap_or_default();
        let fonts: Vec<HFONT> = labels.iter().map(|c| if indic(c) { self.fonts.chip_in } else { self.fonts.chip }).collect();
        let widths: Vec<i32> = labels
            .iter()
            .zip(&fonts)
            .map(|(c, bf)| (text_w(self.bub.dc, *bf, c) + self.sx(28.0)).max(self.sx(64.0)).min(most))
            .collect();
        let mut rows: Vec<Vec<usize>> = Vec::new();
        let mut row_w = 0;
        for (i, bw) in widths.iter().enumerate() {
            match rows.last_mut() {
                Some(row) if row_w + gap + bw <= most => {
                    row.push(i);
                    row_w += gap + bw;
                }
                _ => {
                    rows.push(vec![i]);
                    row_w = *bw;
                }
            }
        }
        let rows_w = rows
            .iter()
            .map(|r| r.iter().map(|&i| widths[i]).sum::<i32>() + gap * (r.len() as i32 - 1))
            .max()
            .unwrap_or(0);
        let tw = one.max(rows_w).min(most);
        let th = wrapped_h(self.bub.dc, f, &cap.text, tw).clamp(line, line * 8);
        let n_rows = rows.len() as i32;
        let below = if n_rows == 0 { 0 } else { self.sx(10.0) + n_rows * btn_h + (n_rows - 1) * gap };
        let (w, h) = (sh + pad_l + tw + pad_r + sh, sh + pad_v + th + below + pad_v + sh);
        self.bub.resize(w, h);
        let (x, y, tail) = self.bubble_spot();
        self.bub_at = (x, y);
        self.bub.buf.fill([0.0; 4]);
        let (shf, rad) = (sh as f32, self.sxf(16.0).min((h - 2 * sh) as f32 * 0.5));
        let rect = [shf, shf, (w - sh) as f32, (h - sh) as f32];
        draw_glass(&mut self.bub.buf, w, h, rect, rad, 1.0, VIOLET, 0.55, shf);
        if let Some((side, at)) = tail {
            self.draw_tail(rect, rad, side, at);
        }
        let (mcx, mcy) = (shf + self.sxf(19.0), (sh + pad_v + line / 2) as f32);
        let small = self.sxf(18.0);
        draw_mark(&mut self.bub.buf, w, h, &self.mark_big, mcx, mcy, small, 0.0, 1.0, 0.0);
        let flags = DT_LEFT | DT_WORDBREAK | DT_END_ELLIPSIS;
        self.bub.draw_text(f, ON_GLASS, &cap.text, sh + pad_l, sh + pad_v, tw, th, flags);
        let mut buttons = Vec::new();
        let mut by = (sh + pad_v + th + self.sx(10.0)) as f32;
        for row in &rows {
            let mut bx = (sh + pad_l) as f32;
            for &i in row {
                let b = [bx, by, bx + widths[i] as f32, by + btn_h as f32];
                let on = self.bub_hover == Some(i);
                let rr = (b[3] - b[1]) * 0.5;
                if i == 0 {
                    let top = if on { [156.0, 128.0, 255.0] } else { [136.0, 106.0, 247.0] };
                    draw_jelly_pill(&mut self.bub.buf, w, h, b[0], b[1], b[2], b[3], rr, top, VIOLET, 1.0, LAVENDER, 0.55);
                } else {
                    let fill = if on { [90.0, 78.0, 138.0] } else { [62.0, 54.0, 98.0] };
                    draw_jelly_pill(&mut self.bub.buf, w, h, b[0], b[1], b[2], b[3], rr, fill, fill, 0.95, LAVENDER, 0.35);
                }
                let single = DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS;
                self.bub.draw_text(fonts[i], ON_GLASS, &labels[i], b[0] as i32, b[1] as i32, widths[i], btn_h, single);
                buttons.push(b);
                bx += (widths[i] + gap) as f32;
            }
            by += (btn_h + gap) as f32;
        }
        let mut close = [0.0f32; 3];
        if asking {
            close = [rect[2] - self.sxf(15.0), rect[1] + self.sxf(15.0), self.sxf(8.0)];
            let on = self.bub_hover == Some(usize::MAX);
            let col = if on { [220.0, 38.0, 70.0] } else { [62.0, 54.0, 98.0] };
            draw_disc_aa(&mut self.bub.buf, w, h, close[0], close[1], close[2], col, 1.0);
            let (s, lw, white) = (self.sxf(2.6), self.sxf(0.75), [255.0f32; 3]);
            draw_seg_aa(&mut self.bub.buf, w, h, close[0] - s, close[1] - s, close[0] + s, close[1] + s, lw, white, 1.0);
            draw_seg_aa(&mut self.bub.buf, w, h, close[0] - s, close[1] + s, close[0] + s, close[1] - s, lw, white, 1.0);
        }
        if let Some(a) = self.ask.as_mut() {
            a.buttons = buttons;
            a.close = close;
        }
        self.bub.commit();
    }

    /// The bubble's tail: a small triangle out of `side` ('l', 'r', 't') of `rect` at `at` (bubble pixels), in
    /// the glass colour, pointing at what the question is about.
    pub(super) fn draw_tail(&mut self, rect: [f32; 4], rad: f32, side: char, at: f32) {
        let (w, h) = (self.bub.w, self.bub.h);
        let (len, half) = (self.sxf(8.0), self.sxf(7.0));
        let along = |lo: f32, hi: f32| at.max(lo + rad + half).min(hi - rad - half);
        let pts = match side {
            'l' => {
                let y = along(rect[1], rect[3]);
                [(rect[0] + 0.5, y - half), (rect[0] - len, y), (rect[0] + 0.5, y + half)]
            }
            'r' => {
                let y = along(rect[1], rect[3]);
                [(rect[2] - 0.5, y - half), (rect[2] + len, y), (rect[2] - 0.5, y + half)]
            }
            _ => {
                let x = along(rect[0], rect[2]);
                [(x - half, rect[1] + 0.5), (x, rect[1] - len), (x + half, rect[1] + 0.5)]
            }
        };
        let ny = ((pts[1].1 - rect[1]) / (rect[3] - rect[1]).max(1.0)).clamp(0.0, 1.0);
        // it opens into the bubble: the bubble's own line stops where the tail begins
        let (ix, iy) = match side {
            'l' => (2.0, 0.0),
            'r' => (-2.0, 0.0),
            _ => (0.0, 2.0),
        };
        let open = [(pts[0].0 + ix, pts[0].1 + iy), pts[0], pts[1], pts[2], (pts[2].0 + ix, pts[2].1 + iy)];
        fill_poly(&mut self.bub.buf, w, h, &open, mix3([46.0, 39.0, 76.0], GLASS, ny), GLASS_A, true);
        let lw = self.sxf(0.55);
        draw_seg_aa(&mut self.bub.buf, w, h, pts[0].0, pts[0].1, pts[1].0, pts[1].1, lw, VIOLET, 0.55);
        draw_seg_aa(&mut self.bub.buf, w, h, pts[1].0, pts[1].1, pts[2].0, pts[2].1, lw, VIOLET, 0.55);
    }

    /// Next to what her question is about, else (a question) under the chips, else next to her cursor, else
    /// under the bar; on the screen. With a thing on the screen, also the tail: the bubble's side facing it
    /// ('l' left, 'r' right, 't' top) and where along that side (bubble pixels).
    pub(super) unsafe fn bubble_spot(&self) -> (i32, i32, Option<(char, f32)>) {
        let (bw, bh, sh, gap) = (self.bub.w, self.bub.h, self.sx(SHADOW), self.sx(10.0));
        let (l, t, r, b) = if let Some(n) = self.bub_near {
            (n.left, n.top, n.right, n.bottom)
        } else {
            let (cx, under) = (self.x + self.bar_w / 2, self.y + self.lay.used as i32);
            (cx - 1, under, cx + 1, under)
        };
        let mon = monitor_work_at((l + r) / 2, (t + b) / 2);
        let mid = (t + b) / 2;
        let (mut x, mut side) = (r + gap - sh, 'l');
        // beside a small thing the bubble is centred on it; beside a tall one, level with its top
        let mut y = if self.bub_near.is_some() && b - t < bh - 2 * sh { mid - bh / 2 } else { t - sh };
        if x + bw - sh > mon.right {
            x = l - gap - bw + sh; // to the left of it
            side = 'r';
        }
        if x + sh < mon.left || self.bub_near.is_none() {
            x = (l + r) / 2 - bw / 2; // under it
            y = b + gap - sh;
            side = 't';
        }
        let x = x.clamp(mon.left - sh, (mon.right - bw + sh).max(mon.left - sh));
        let y = y.clamp(mon.top - sh, (mon.bottom - bh + sh).max(mon.top - sh));
        let tail = self.bub_near.map(|_| (side, if side == 't' { ((l + r) / 2 - x) as f32 } else { (mid - y) as f32 }));
        (x, y, tail)
    }
}
