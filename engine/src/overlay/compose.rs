//! The box the mark turns into: typing, speaking and sending.
use super::*;

impl Ui {
    /// The mark turns into the input box and takes the keyboard (his window gets it back when the box closes).
    pub(super) unsafe fn open_compose(&mut self, text: String) {
        if let Some(c) = self.compose.as_mut().filter(|c| !c.closing) {
            if !text.is_empty() {
                c.text = text;
            }
            self.focus_compose();
            return;
        }
        self.hush(); // he types now, until the box closes
        let before = GetForegroundWindow();
        self.compose = Some(Compose {
            text,
            at: Instant::now(),
            closing: false,
            focused: false,
            before,
            surrogate: 0,
        });
        self.typing.store(true, Ordering::SeqCst);
        self.hover = Hover::None;
        self.pace.0 = true;
        self.bar_dirty = true;
        if !cfg!(test) {
            self.focus_compose();
        }
    }

    pub(super) unsafe fn focus_compose(&mut self) {
        let _ = SetForegroundWindow(self.bar.hwnd);
        let _ = SetFocus(Some(self.bar.hwnd));
        let mine = GetForegroundWindow() == self.bar.hwnd;
        if let Some(c) = self.compose.as_mut() {
            c.focused = mine;
        }
        self.bar_dirty = true;
    }

    /// The box goes back into the mark; `give_back`: his window in front again (not when he clicked elsewhere).
    pub(super) unsafe fn close_compose(&mut self, give_back: bool) {
        let Some(c) = self.compose.as_mut().filter(|c| !c.closing) else {
            return;
        };
        c.closing = true;
        c.focused = false;
        c.at = Instant::now();
        let before = c.before;
        self.pace.0 = true;
        if self.voice && self.mic == Mic::Ready {
            self.mic = Mic::Listening; // it listens again, however the box was closed
            self.mic_level = 0.0;
            self.voice = false;
            (self.on_mic)("start");
        }
        self.bar_dirty = true;
        if give_back
            && GetForegroundWindow() == self.bar.hwnd
            && !before.is_invalid()
            && IsWindow(Some(before)).as_bool()
        {
            let _ = SetForegroundWindow(before);
        }
    }

    /// The round button: the microphone while the box is empty, the end of speaking while it listens, else Enter.
    pub(super) unsafe fn press_send(&mut self) {
        let empty = self.compose.as_ref().is_some_and(|c| !c.closing && c.text.trim().is_empty());
        match self.mic {
            Mic::Listening => {
                self.mic = Mic::Writing;
                self.voice = true;
                (self.on_mic)("stop");
            }
            Mic::Writing => {}
            Mic::Ready if empty => {
                self.voice = true;
                self.close_compose(true); // back to voice: the box makes room, his window has the keyboard again
            }
            Mic::Deaf if empty => (self.on_mic)("start"), // the answer says what is missing
            _ => self.submit_compose(),
        }
        self.bar_dirty = true;
    }

    /// Stop listening and forget what was said.
    pub(super) fn hush(&mut self) {
        if matches!(self.mic, Mic::Listening | Mic::Writing) {
            self.mic = Mic::Ready;
            self.voice = true;
            (self.on_mic)("cancel");
        }
    }

    /// The words are there: into the box, and on their way unless a question waits for his own yes.
    pub(super) unsafe fn heard(&mut self, text: String, send: bool, more: bool) {
        let go = send && self.ask.is_none();
        let on = go && more && self.mic == Mic::Listening;
        if !on {
            self.mic = Mic::Ready;
        }
        self.bar_dirty = true;
        if text.trim().is_empty() {
            return;
        }
        if !self.compose.as_ref().is_some_and(|c| !c.closing) {
            self.said = None; // his words are the task's title now
            if !go {
                return self.open_compose(text);
            }
            self.title = chars(&text, 90);
            self.rest = None;
            self.cue = ActionCue::Reading;
            self.note = "Sent to Viola".into();
            return (self.on_typed)(text);
        }
        let Some(c) = self.compose.as_mut() else {
            return;
        };
        if on {
            // the box stays and listens on; the keyboard goes back to his window, where the work happens
            c.text.clear();
            c.focused = false;
            let before = c.before;
            self.typing.store(false, Ordering::SeqCst);
            self.title = chars(&text, 90);
            self.rest = None;
            self.cue = ActionCue::Reading;
            self.note = "Sent to Viola".into();
            (self.on_typed)(text);
            if GetForegroundWindow() == self.bar.hwnd && !before.is_invalid() && IsWindow(Some(before)).as_bool() {
                let _ = SetForegroundWindow(before);
            }
            return;
        }
        c.text = text;
        if go {
            self.submit_compose();
        } else {
            self.focus_compose();
        }
    }

    /// Enter: what he typed goes to Viola, and into the chip as the task.
    pub(super) unsafe fn submit_compose(&mut self) {
        let text = self
            .compose
            .as_ref()
            .filter(|c| !c.closing)
            .map(|c| c.text.split_whitespace().collect::<Vec<_>>().join(" "))
            .unwrap_or_default();
        if text.is_empty() {
            return;
        }
        (self.on_typed)(text.clone());
        self.title = chars(&text, 90);
        self.rest = None;
        self.cue = ActionCue::Reading;
        self.note = "Sent to Viola".into();
        self.close_compose(true);
    }

    /// One WM_CHAR while the box is open.
    pub(super) unsafe fn typed(&mut self, unit: u16) {
        let Some(c) = self.compose.as_mut().filter(|c| !c.closing) else {
            return;
        };
        if unit == 0x0D && matches!(self.mic, Mic::Listening | Mic::Writing) {
            return self.press_send();
        }
        if unit >= 0x20 && matches!(self.mic, Mic::Listening | Mic::Writing) {
            self.mic = Mic::Ready; // he types instead
            self.voice = true;
            (self.on_mic)("cancel");
        }
        match unit {
            0x0D => return self.submit_compose(),
            0x1B => return self.close_compose(true),
            0x16 => return self.paste(),
            0x08 => {
                c.text.pop();
            }
            0x7F => {
                // Ctrl+Backspace: the last word
                let kept = c.text.trim_end().rfind(' ').map(|i| i + 1).unwrap_or(0);
                c.text.truncate(kept);
            }
            0xD800..=0xDBFF => c.surrogate = unit,
            0xDC00..=0xDFFF => {
                if c.surrogate != 0 {
                    if let Some(Ok(ch)) = char::decode_utf16([c.surrogate, unit]).next() {
                        c.text.push(ch);
                    }
                }
                c.surrogate = 0;
            }
            u if u < 0x20 => {}
            u => {
                if let Some(ch) = char::from_u32(u as u32) {
                    c.text.push(ch);
                }
            }
        }
        if c.text.chars().count() > 2000 {
            c.text = c.text.chars().take(2000).collect();
        }
        self.bar_dirty = true;
    }

    /// Ctrl+V: the clipboard's text, on one line.
    pub(super) unsafe fn paste(&mut self) {
        use windows::Win32::Foundation::HGLOBAL;
        use windows::Win32::System::DataExchange::{CloseClipboard, GetClipboardData, OpenClipboard};
        use windows::Win32::System::Memory::{GlobalLock, GlobalUnlock};
        if OpenClipboard(Some(self.bar.hwnd)).is_err() {
            return;
        }
        let mut got = String::new();
        if let Ok(hnd) = GetClipboardData(13) {
            // CF_UNICODETEXT
            let g = HGLOBAL(hnd.0);
            let p = GlobalLock(g) as *const u16;
            if !p.is_null() {
                let mut n = 0;
                while n < 4000 && *p.add(n) != 0 {
                    n += 1;
                }
                got = String::from_utf16_lossy(std::slice::from_raw_parts(p, n));
                let _ = GlobalUnlock(g);
            }
        }
        let _ = CloseClipboard();
        if let Some(c) = self.compose.as_mut().filter(|c| !c.closing) {
            c.text.push_str(&got.split_whitespace().collect::<Vec<_>>().join(" "));
            self.bar_dirty = true;
        }
    }

    /// 0 (the mark) to 1 (the open box), eased; the box closes back into the mark.
    pub(super) fn compose_k(&self, now: Instant) -> f32 {
        let Some(c) = &self.compose else {
            return 0.0;
        };
        let t = now.duration_since(c.at).as_secs_f32();
        match (c.closing, self.reduced) {
            (false, true) => 1.0,
            (true, true) => 0.0,
            (false, false) => out3(t / MORPH_OPEN),
            (true, false) => 1.0 - out3(t / MORPH_CLOSE),
        }
    }
}
