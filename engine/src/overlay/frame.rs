//! One frame after the other: messages, movement, and closing.
use super::*;

impl Ui {
    pub(super) fn slide(
        &mut self,
        h: HWND,
        from: (i32, i32),
        to: (i32, i32),
        alpha: (f64, f64),
        ms: f64,
        then: Then,
    ) {
        let (start_x, start_y, start_a) =
            if let Some(prev) = self.anims.iter().find(|a| a.hwnd == h) {
                let k = (Instant::now().duration_since(prev.start).as_secs_f64() * 1000.0
                    / prev.ms.max(1.0))
                .min(1.0);
                (
                    ease(prev.from.0, prev.to.0, k),
                    ease(prev.from.1, prev.to.1, k),
                    ease(prev.from.2, prev.to.2, k),
                )
            } else {
                (from.0 as f64, from.1 as f64, alpha.0)
            };
        self.anims.retain(|a| a.hwnd != h);
        if self.reduced || ms <= 0.0 {
            unsafe {
                if let Some(surf) = self.surface_mut(h) {
                    surf.set_pos_alpha(to.0, to.1, alpha.1);
                }
                self.finish_then(then);
            }
            return;
        }
        unsafe {
            if let Some(surf) = self.surface_mut(h) {
                surf.set_pos_alpha(start_x.round() as i32, start_y.round() as i32, start_a);
            }
        }
        self.pace.0 = true; // from the next picture on, not from the next slow tick
        self.anims.push(Anim {
            hwnd: h,
            from: (start_x, start_y, start_a),
            to: (to.0 as f64, to.1 as f64, alpha.1),
            start: Instant::now(),
            ms,
            then,
        });
    }

    pub(super) unsafe fn finish_then(&mut self, then: Then) {
        match then {
            Then::Nothing => {}
            Then::Docked(side) => {
                let _ = ShowWindow(self.bar.hwnd, SW_HIDE);
                let mw = self.mon_work;
                let tx = if side == Side::Left {
                    mw.left + self.sx(4.0)
                } else {
                    mw.right - self.tab_w - self.sx(4.0)
                };
                let ty = self
                    .y
                    .min(mw.bottom - self.tab_h - self.sx(24.0))
                    .max(mw.top + self.sx(24.0));
                self.tab.x = tx;
                self.tab.y = ty;
                self.tab.alpha = 0.96;
                self.paint_tab();
                let _ = SetWindowPos(
                    self.tab.hwnd,
                    Some(HWND_TOPMOST),
                    tx,
                    ty,
                    self.tab_w,
                    self.tab_h,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                );
                self.tab.present();
            }
            Then::Gone => {
                self.gone();
            }
            Then::Hidden(h) => {
                let _ = ShowWindow(h, SW_HIDE);
            }
        }
    }

    pub(super) unsafe fn tick(&mut self) {
        let tick_start = Instant::now();
        let now = tick_start;
        if let Some(p) = &mut self.pointer {
            if p.step(now, self.ask.is_some()) {
                self.cursor_renders += 1;
            }
        }
        let mut finished = Vec::new();
        for i in 0..self.anims.len() {
            let (h, nx, ny, na, done) = {
                let a = &self.anims[i];
                let k =
                    (now.duration_since(a.start).as_secs_f64() * 1000.0 / a.ms.max(1.0)).min(1.0);
                (
                    a.hwnd,
                    ease(a.from.0, a.to.0, k).round() as i32,
                    ease(a.from.1, a.to.1, k).round() as i32,
                    ease(a.from.2, a.to.2, k),
                    k >= 1.0,
                )
            };
            if let Some(surf) = self.surface_mut(h) {
                surf.set_pos_alpha(nx, ny, na);
            }
            if done {
                finished.push(i);
            }
        }
        for i in finished.into_iter().rev() {
            let a = self.anims.remove(i);
            let is_gone = matches!(a.then, Then::Gone);
            self.finish_then(a.then);
            if is_gone {
                return;
            }
        }

        let mut det_dirty = false;
        while let Ok(m) = self.rx.try_recv() {
            match m {
                Msg::Rest(listening) => {
                    if self.rest != Some(listening) {
                        self.rest = Some(listening);
                        self.title.clear();
                        self.mood = vee::Mood::Listening;
                        self.mood_at = now;
                        self.note = "Ask about the screen, or say what to do".into();
                        self.bar_dirty = true;
                        det_dirty = true;
                    }
                }
                Msg::Say(t) => {
                    self.bar_dirty |= self.rest.take().is_some();
                    let next_mood = vee::mood_for(&t);
                    let next_cue = ActionCue::from_note(&t);
                    if next_mood != self.mood {
                        self.mood = next_mood;
                        self.mood_at = now;
                    }
                    self.bar_dirty |= next_cue != self.cue;
                    self.cue = next_cue;
                    if self.note != t {
                        self.note = t;
                        self.bar_dirty = true;
                        det_dirty = true;
                    }
                }
                Msg::Event(mood, cue, t) => {
                    self.bar_dirty |= self.rest.take().is_some();
                    if mood != self.mood {
                        self.mood = mood;
                        self.mood_at = now;
                        self.bar_dirty = true;
                    }
                    if cue != self.cue {
                        self.cue = cue;
                        self.bar_dirty = true;
                    }
                    if self.note != t {
                        self.note = t;
                        self.bar_dirty = true;
                        det_dirty = true;
                    }
                }
                Msg::Board(b) => {
                    if b.waiting != self.board.waiting && self.ask.is_none() {
                        match b.waiting.as_deref() {
                            Some(q) => self.show_bubble(q, true, true),
                            None if self.bub_from_board => self.hide_bubble(),
                            None => {}
                        }
                    }
                    self.bar_dirty |= b.goal != self.board.goal;
                    self.board = b;
                    det_dirty = true;
                }
                Msg::Title(t) => {
                    if !t.trim().is_empty() && chars(t.trim(), 90) != self.title {
                        self.stopped = None; // a new task: the old refusal is over
                    }
                    self.title = chars(t.trim(), 90);
                    self.bar_dirty = true;
                }
                Msg::Chip(kind, text) => {
                    self.chip2 = (!kind.is_empty() && !text.trim().is_empty()).then_some((kind, text, now));
                    self.bar_dirty = true;
                }
                Msg::Caption { text, who, done } => {
                    if who == "her" {
                        self.show_bubble(&text, done, false);
                    } else {
                        let text = text.split_whitespace().collect::<Vec<_>>().join(" ");
                        let at = self.said.as_ref().filter(|s| !s.done).map(|s| s.at).unwrap_or(now);
                        self.said = (!text.is_empty()).then_some(Caption { text, done, at: if done { now } else { at } });
                        self.bar_dirty = true;
                    }
                }
                Msg::Near(l, t, r, b) => {
                    self.bub_near = (r > l && b > t).then_some(RECT { left: l, top: t, right: r, bottom: b });
                }
                Msg::Guide(Some(at), text) => self.show_guide(at, &text),
                Msg::Guide(None, _) => self.hide_guide(),
                Msg::Compose(Some(text)) => self.open_compose(text),
                Msg::Compose(None) => self.close_compose(true),
                Msg::Mic(state, level) => {
                    let (was, loud) = (self.mic, self.mic_level);
                    self.mic = match state.as_str() {
                        "ready" => Mic::Ready,
                        "on" if self.mic == Mic::Writing => Mic::Writing, // a late loudness after he pressed stop
                        "on" => Mic::Listening,
                        "busy" => Mic::Writing,
                        "deaf" => Mic::Deaf,
                        _ => Mic::Off,
                    };
                    self.mic_level = self.mic_level * 0.5 + level.clamp(0.0, 1.0) * 0.5;
                    // it may listen for hours: with the box closed the bar is only drawn again when something is to be seen
                    self.bar_dirty |= self.compose.is_some() || was != self.mic || (self.mic_level - loud).abs() > 0.06;
                }
                Msg::Heard { text, send, more } => self.heard(text, send, more),
                Msg::Words(text) => {
                    if let Some(c) = self.compose.as_mut().filter(|c| !c.closing && self.mic == Mic::Listening) {
                        c.text = text;
                        self.bar_dirty = true;
                    } else if self.mic == Mic::Listening {
                        let at = self.said.as_ref().filter(|s| !s.done).map(|s| s.at).unwrap_or(now);
                        self.said = (!text.trim().is_empty()).then_some(Caption { text, done: false, at });
                        self.bar_dirty = true;
                    }
                }
                Msg::Ask { id, text, choices, spots, near } => {
                    if choices.is_empty() && text.trim().is_empty() {
                        if self.ask.as_ref().is_some_and(|a| id.is_empty() || a.id == id) {
                            self.hide_bubble();
                        }
                    } else {
                        let text = if text.trim().is_empty() { "Choose one".to_string() } else { text };
                        self.bub_near = near.filter(|n| n.right > n.left && n.bottom > n.top);
                        self.ask = Some(Ask {
                            id,
                            choices: choices.into_iter().take(4).collect(),
                            spots,
                            buttons: vec![],
                            close: [0.0; 3],
                        });
                        self.bub_hover = None;
                        self.show_bubble(&text, true, false);
                    }
                }
                Msg::Stopped(step, why) => {
                    let (step, why) = (step.trim().to_string(), why.trim().to_string());
                    self.stopped = (!why.is_empty()).then(|| {
                        let text = if step.is_empty() {
                            format!("Stopped: {why}")
                        } else {
                            format!("\u{201c}{}\u{201d} was stopped: {why}", chars(&step, 60))
                        };
                        (text, now)
                    });
                    self.bar_dirty = true;
                }
                Msg::Point(x, y) => {
                    if let Some(p) = &mut self.pointer {
                        let dist = (((x as f64 - p.x).powi(2)) + ((y as f64 - p.y).powi(2))).sqrt();
                        let ms =
                            flight_duration(dist, self.scale, self.reduced).as_secs_f64() * 1000.0;
                        p.fly(x as f64, y as f64, ms);
                        self.bar_dirty = true;
                    }
                }
                Msg::Tap => {
                    if let Some(p) = &mut self.pointer {
                        p.ripple = Some(now);
                        p.stay(0.0);
                    }
                }
                Msg::ToggleDetails => {
                    self.toggle_details();
                }
                Msg::Dock(side) => {
                    self.dock(side);
                }
                Msg::Undock => {
                    self.undock();
                }
                Msg::Close => {
                    self.close();
                    return;
                }
            }
        }
        if det_dirty && self.det_open {
            self.render_details();
        }
        if self.closing {
            return;
        }

        // things that end by themselves
        if self.compose.as_ref().is_some_and(|c| c.closing && (self.reduced || now.duration_since(c.at).as_secs_f32() >= MORPH_CLOSE)) {
            self.compose = None;
            self.typing.store(false, Ordering::SeqCst);
            self.bar_dirty = true;
        }
        if self.said.as_ref().is_some_and(|s| s.done && now.duration_since(s.at) >= Duration::from_millis(4400)) {
            self.said = None;
            self.bar_dirty = true;
        }
        if self.chip2.as_ref().is_some_and(|c| now.duration_since(c.2) >= Duration::from_secs(45)) {
            self.chip2 = None; // nobody cleared it: it is old news
            self.bar_dirty = true;
        }
        if self.guide_until.is_some_and(|t| now >= t || GetAsyncKeyState(VK_LBUTTON.0 as i32) != 0) {
            self.hide_guide(); // the user has clicked, or it is old news
        }
        if self.guide_until.is_some() && now.duration_since(self.guide_look) >= Duration::from_millis(200) {
            self.guide_look = now;
            if let Some(seen) = page_in_front() {
                match &self.guide_on {
                    Some(on) if *on != seen => self.hide_guide(), // another window or page: the box would point at nothing
                    Some(_) => {}
                    None => self.guide_on = Some(seen),
                }
            }
        }
        if self.bub_until.is_some_and(|t| now >= t) {
            self.hide_bubble();
        }
        if self.stopped.as_ref().is_some_and(|s| now.duration_since(s.1) >= Duration::from_secs(60)) {
            self.stopped = None; // nobody closed it: old news
            self.bar_dirty = true;
        }

        let wobbling = self.step_wobble();
        let moving = self.transitions(now);
        let alive = !self.reduced && self.docked.is_none();
        // what glides and breathes while she works or listens is drawn as smoothly; waiting for him, it is all but still
        let lively = alive && (self.busy() || self.rest == Some(true) || self.mic == Mic::Listening);
        let pause = Duration::from_millis(if lively { 12 } else { 48 });
        if self.bar_dirty || moving || (alive && now.duration_since(self.last_draw) >= pause) {
            self.paint_bar();
            self.bar_dirty = false;
            self.last_draw = now;
            self.follow_bar();
        }

        let need_fast = moving
            || lively
            || !self.anims.is_empty()
            || wobbling
            || self
                .pointer
                .as_ref()
                .is_some_and(|p| p.shown);
        let pace = (need_fast, alive);
        if pace != self.pace {
            self.pace = pace;
            SetTimer(
                Some(self.bar.hwnd),
                1,
                if alive { 48 } else { 90 },
                None,
            );
        }

        let elapsed_ms = tick_start.elapsed().as_secs_f64() * 1000.0;
        if self.tick_times.len() < 4096 {
            self.tick_times.push(elapsed_ms);
        }
    }

    /// True while something on the bar changes from frame to frame (then it is drawn with every refresh).
    pub(super) fn transitions(&self, now: Instant) -> bool {
        if self.reduced {
            return false;
        }
        let young = |at: Instant, s: f32| now.duration_since(at).as_secs_f32() < s;
        young(self.born, 0.45)
            || self.compose.as_ref().is_some_and(|c| young(c.at, MORPH_OPEN.max(MORPH_CLOSE) + 0.02))
            || self.compose.is_some() && matches!(self.mic, Mic::Listening | Mic::Writing)
            || self.chip_fade.as_ref().is_some_and(|c| young(c.at, 0.24))
            || self.chip2.as_ref().is_some_and(|c| young(c.2, 0.2))
            || self.said.as_ref().is_some_and(|s| young(s.at, 0.2) || s.done && !young(s.at, 3.9))
            || self.stopped.as_ref().is_some_and(|s| young(s.1, 0.2))
    }

    pub(super) unsafe fn close(&mut self) {
        if self.closing {
            return;
        }
        self.closing = true;
        let _ = ShowWindow(self.det.hwnd, SW_HIDE);
        let _ = ShowWindow(self.bub.hwnd, SW_HIDE);
        let _ = ShowWindow(self.guide.hwnd, SW_HIDE);
        self.det_open = false;
        self.wobble = None;
        let _ = ShowWindow(self.tab.hwnd, SW_HIDE);
        if let Some(p) = &self.pointer {
            let _ = ShowWindow(p.hwnd, SW_HIDE);
        }
        if self.compose.is_some() {
            self.close_compose(true);
        }
        if IsWindowVisible(self.bar.hwnd).as_bool() && !self.reduced {
            let r = rect_of(self.bar.hwnd);
            self.slide(
                self.bar.hwnd,
                (r.left, r.top),
                (r.left, r.top - self.sx(10.0)),
                (self.bar.alpha, 0.0),
                170.0,
                Then::Gone,
            );
        } else {
            self.gone();
        }
    }

    pub(super) unsafe fn gone(&mut self) {
        let _ = KillTimer(Some(self.bar.hwnd), 1);
        self.record_stats();
        for h in [self.bar.hwnd, self.det.hwnd, self.tab.hwnd, self.bub.hwnd, self.guide.hwnd] {
            let _ = DestroyWindow(h);
        }
        if let Some(p) = &self.pointer {
            let _ = DestroyWindow(p.hwnd);
        }
        PostQuitMessage(0);
    }
}
