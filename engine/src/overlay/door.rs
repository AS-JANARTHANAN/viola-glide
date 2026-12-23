//! The handle the rest of the program holds: every call becomes a message for the bar's own thread.
use super::*;

/// Measured overlay frame & stop-response metrics for verification.
#[derive(Clone, Debug, Default)]
pub struct PerfStats {
    pub tick_samples: usize,
    pub p95_tick_ms: f64,
    pub max_tick_ms: f64,
    pub dropped_frames: usize,
    pub bar_paints: usize,
    pub cursor_renders: usize,
}

/// One row of the progress view's TASKS list.
#[derive(Clone, Debug)]
pub struct TaskRow {
    pub label: String,
    /// "running", "queued", "done" or "failed".
    pub state: String,
    pub started: Option<Instant>,
    pub urgent: bool,
}

/// What the progress view shows: the task, its steps so far, what it waits for, the task list.
#[derive(Clone, Debug, Default)]
pub struct Board {
    pub goal: String,
    pub steps: Vec<String>,
    pub waiting: Option<String>,
    pub tasks: Vec<TaskRow>,
}

/// The round button of the input box while nothing is typed: the microphone. While he is listened to, the box is closed and the
/// chip says "Listening"; a touch opens the box to type. Deaf: nothing on this PC can listen, and a press says why.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Mic {
    Off,
    Deaf,
    Ready,
    Listening,
    Writing,
}

pub(super) enum Msg {
    /// The microphone's state ("off", "ready", "on", "busy") and how loud it is (0 to 1).
    Mic(String, f32),
    /// The words so far, while he is still speaking.
    Words(String),
    /// What was said: into the box, and sent like typed words when `send` (never while a question is open). `more`: it
    /// goes on listening for what comes next.
    Heard { text: String, send: bool, more: bool },
    Say(String),
    /// Live with no task: listening on a call, or just ready.
    Rest(bool),
    Event(vee::Mood, ActionCue, String),
    Board(Board),
    /// Viola's own cursor flies to this screen point.
    Point(i32, i32),
    /// A press at the cursor: a ripple.
    Tap,
    ToggleDetails,
    Dock(Side),
    Undock,
    Close,
    /// The task's short title for the chip (empty: back to the board's goal or the state).
    Title(String),
    /// The second chip: kind "slow" (a page or the line is slow), "check" (a sensitive step is checked), "" clears.
    Chip(String, String),
    /// His words (who "him", under the chips) or her reply (who "her", in the bubble next to her cursor).
    Caption { text: String, who: String, done: bool },
    /// Her bubble next to this screen rectangle instead of her cursor (what her question is about).
    Near(i32, i32, i32, i32),
    /// Guide mode: a box round what the user should press, with these words; None takes it away.
    Guide(Option<RECT>, String),
    /// Opens the input box with this text (Some), or closes it (None). For tests and the hotkey.
    Compose(Option<String>),
    /// A question with answer buttons in her bubble, beside `near` (else under the chips). No text and no
    /// choices takes the question with this id away (any question, for an empty id).
    Ask { id: String, text: String, choices: Vec<String>, spots: Vec<Option<RECT>>, near: Option<RECT> },
    /// A step the rules refused (step, why), as a card under the chips until he closes it; empty takes it away.
    Stopped(String, String),
}

/// The way to the bar's thread. A message wakes it at once: at rest it would only look at its next, slower tick.
#[derive(Clone)]
pub(super) struct Door {
    pub(super) tx: Sender<Msg>,
    pub(super) wins: Arc<Mutex<Vec<isize>>>,
}

impl Door {
    pub(super) fn send(&self, m: Msg) -> Result<(), SendError<Msg>> {
        self.tx.send(m)?;
        if let Some(&bar) = self.wins.lock().unwrap_or_else(|p| p.into_inner()).first() {
            unsafe {
                let _ = PostMessageW(Some(HWND(bar as *mut _)), WM_APP, WPARAM(0), LPARAM(0));
            }
        }
        Ok(())
    }
}

/// A handle to the overlay; cheap to clone. Closing takes it off the screen.
#[derive(Clone)]
pub struct Overlay {
    pub(super) tx: Door,
    pub(super) wins: Arc<Mutex<Vec<isize>>>,
    pub(super) done: Arc<Mutex<Option<Receiver<()>>>>,
    pub(super) stopped: Arc<AtomicBool>,
    pub(super) last_point: Arc<Mutex<(i32, i32)>>,
    pub(super) scale: f64,
    pub(super) reduced: bool,
    pub(super) stats: Arc<Mutex<PerfStats>>,
    /// Rectangles of what the bar shows right now, in its window (the window is larger than its pieces).
    pub(super) hot: Arc<Mutex<Vec<RECT>>>,
    /// The input box is open: his keys go to Viola, they are not him using the screen.
    pub(super) typing: Arc<AtomicBool>,
    /// Her bubble while it has answer buttons (screen rectangle): pressing there is him handling Viola.
    pub(super) bub_hot: Arc<Mutex<Option<RECT>>>,
}

impl Overlay {
    /// Shows the bar.
    /// `on_stop` runs immediately when the user presses Stop on the bar.
    pub fn start(on_stop: impl Fn() + Send + 'static) -> Overlay {
        Self::start_with(on_stop, |_| {})
    }

    /// Shows the bar; `on_typed` gets what he typed in the input box when he presses Enter.
    pub fn start_with(on_stop: impl Fn() + Send + 'static, on_typed: impl Fn(String) + Send + 'static) -> Overlay {
        Self::start_full(on_stop, on_typed, |_, _, _| {}, |_| {})
    }

    /// Shows the bar; `on_answer` gets (question id, answer number, answer) when he himself presses an answer
    /// button in her bubble (never Viola's own, injected, clicks); `on_mic` gets "start", "stop" or "cancel".
    pub fn start_full(
        on_stop: impl Fn() + Send + 'static,
        on_typed: impl Fn(String) + Send + 'static,
        on_answer: impl Fn(String, usize, String) + Send + 'static,
        on_mic: impl Fn(&'static str) + Send + 'static,
    ) -> Overlay {
        let (tx, rx) = channel();
        let (done_tx, done_rx) = channel();
        let wins = Arc::new(Mutex::new(Vec::new()));
        let hot = Arc::new(Mutex::new(Vec::new()));
        let typing = Arc::new(AtomicBool::new(false));
        let typing_shared = typing.clone();
        let stopped = Arc::new(AtomicBool::new(false));
        let stats = Arc::new(Mutex::new(PerfStats::default()));
        let shared = wins.clone();
        let hot_shared = hot.clone();
        let bub_hot = Arc::new(Mutex::new(None));
        let bub_hot_shared = bub_hot.clone();
        let stop_flag = stopped.clone();
        let stats_shared = stats.clone();
        let scale = unsafe {
            win::init_dpi();
            GetDpiForSystem() as f64 / 96.0
        };
        let reduced = reduced_motion_enabled();
        std::thread::Builder::new()
            .name("viola-overlay".into())
            .spawn(move || {
                unsafe {
                    ui_thread(
                        rx,
                        Box::new(move || {
                            stop_flag.store(true, Ordering::SeqCst);
                            on_stop();
                        }),
                        Box::new(on_typed),
                        Box::new(on_answer),
                        Box::new(on_mic),
                        shared,
                        hot_shared,
                        bub_hot_shared,
                        typing_shared,
                        stats_shared,
                    );
                }
                let _ = done_tx.send(());
            })
            .ok();
        Overlay {
            tx: Door { tx, wins: wins.clone() },
            wins,
            done: Arc::new(Mutex::new(Some(done_rx))),
            stopped,
            last_point: Arc::new(Mutex::new((0, 0))),
            scale,
            reduced,
            stats,
            hot,
            typing,
            bub_hot,
        }
    }

    /// True while the input box is open (his typing there is for Viola).
    pub fn composing(&self) -> bool {
        self.typing.load(Ordering::SeqCst)
    }

    /// The task's short title in the chip ("" goes back to the goal on the board, or the state).
    pub fn title(&self, text: &str) {
        let _ = self.tx.send(Msg::Title(text.to_string()));
    }

    /// The second chip: "slow" or "check" with its words; an empty kind takes it away.
    pub fn chip(&self, kind: &str, text: &str) {
        let _ = self.tx.send(Msg::Chip(kind.to_string(), text.to_string()));
    }

    /// His words under the chips (`who` "him"), or her reply next to her cursor (`who` "her"). `done`: the text is
    /// final and fades after a while; otherwise it is still coming in. Empty text takes it away.
    pub fn caption(&self, text: &str, who: &str, done: bool) {
        let _ = self.tx.send(Msg::Caption { text: text.to_string(), who: who.to_string(), done });
    }

    /// Her next bubble goes beside this screen rectangle (the thing her question is about).
    pub fn near(&self, l: i32, t: i32, r: i32, b: i32) {
        let _ = self.tx.send(Msg::Near(l, t, r, b));
    }

    /// Opens the input box with `text` already in it, or closes it.
    pub fn compose(&self, text: Option<&str>) {
        let _ = self.tx.send(Msg::Compose(text.map(str::to_string)));
    }

    /// The microphone in the input box: "off" (no voice key), "ready", "on" (with its loudness) or "busy".
    pub fn mic(&self, state: &str, level: f32) {
        let _ = self.tx.send(Msg::Mic(state.to_string(), level));
    }

    /// The words he said, for the input box; `send` passes them on as if he had pressed Enter.
    pub fn heard(&self, text: &str, send: bool, more: bool) {
        let _ = self.tx.send(Msg::Heard { text: text.to_string(), send, more });
    }

    /// The words so far, shown in the input box while he speaks.
    pub fn words(&self, text: &str) {
        let _ = self.tx.send(Msg::Words(text.to_string()));
    }

    /// A question with answer buttons in her bubble. `spots`: where each answer is on the screen (hovering its
    /// button shows it with her cursor); `near`: what the question is about (the bubble sits beside it).
    pub fn ask(&self, id: &str, text: &str, choices: &[String], spots: &[Option<RECT>], near: Option<RECT>) {
        let _ = self.tx.send(Msg::Ask {
            id: id.into(),
            text: text.into(),
            choices: choices.to_vec(),
            spots: spots.to_vec(),
            near,
        });
    }

    /// Takes the question with this id away (any question, for "").
    pub fn unask(&self, id: &str) {
        let _ = self.tx.send(Msg::Ask { id: id.into(), text: String::new(), choices: vec![], spots: vec![], near: None });
    }

    /// A refused step as a card under the chips: "'step' was stopped: why". An empty `why` takes it away.
    pub fn stopped(&self, step: &str, why: &str) {
        let _ = self.tx.send(Msg::Stopped(step.into(), why.into()));
    }

    /// Updates the bar's status line (derives mood/cue from the message).
    pub fn say(&self, text: &str) {
        let _ = self.tx.send(Msg::Say(text.to_string()));
    }

    /// Live with no task: "Listening" (he is on a call with her) or "Ready", and "Screen shared".
    pub fn rest(&self, listening: bool) {
        let _ = self.tx.send(Msg::Rest(listening));
    }

    /// Updates mascot mood, action cue, and human-readable line from an explicit task event.
    pub fn event(&self, mood: vee::Mood, cue: ActionCue, note: &str) {
        let _ = self.tx.send(Msg::Event(mood, cue, note.to_string()));
    }

    pub fn board(&self, board: Board) {
        let _ = self.tx.send(Msg::Board(board));
    }

    /// Guide mode: a box round this place with a few words beside it. It goes when the user clicks, after half a minute, or with None.
    pub fn guide(&self, at: Option<RECT>, text: &str) {
        let _ = self.tx.send(Msg::Guide(at, text.into()));
    }

    /// Viola's own cursor flies to this screen point, scaling travel time with distance.
    pub fn point(&self, x: i32, y: i32) {
        if self.stopped.load(Ordering::SeqCst) {
            return;
        }
        let dist = {
            let mut prev = self.last_point.lock().unwrap_or_else(|p| p.into_inner());
            let d = if *prev == (0, 0) {
                72.0 * self.scale
            } else {
                (((x - prev.0) as f64).powi(2) + ((y - prev.1) as f64).powi(2)).sqrt()
            };
            *prev = (x, y);
            d
        };
        if self.tx.send(Msg::Point(x, y)).is_ok() {
            let dur = flight_duration(dist, self.scale, self.reduced);
            if dur.is_zero() {
                return;
            }
            let wait_until = Instant::now() + dur + Duration::from_millis(12);
            while Instant::now() < wait_until {
                if self.stopped.load(Ordering::SeqCst) {
                    return;
                }
                std::thread::sleep(Duration::from_millis(10));
            }
        }
    }

    /// The same flight without waiting for it: while Glide works, the cursor shows where it presses and holds nothing up.
    pub fn show_at(&self, x: i32, y: i32) {
        *self.last_point.lock().unwrap_or_else(|p| p.into_inner()) = (x, y);
        let _ = self.tx.send(Msg::Point(x, y));
    }

    /// A press where Viola's cursor is: a small ripple.
    pub fn tap(&self) {
        let _ = self.tx.send(Msg::Tap);
    }

    /// Opens or closes the task details drawer (for testing/isolated demos).
    pub fn toggle_details(&self) {
        let _ = self.tx.send(Msg::ToggleDetails);
    }

    /// Docks the bar to the left or right monitor edge (for testing/isolated demos).
    pub fn dock_side(&self, left: bool) {
        let _ = self
            .tx
            .send(Msg::Dock(if left { Side::Left } else { Side::Right }));
    }

    /// Undocks the bar from the edge tab (for testing/isolated demos).
    pub fn undock(&self) {
        let _ = self.tx.send(Msg::Undock);
    }

    /// Returns measured frame-time and render metrics.
    pub fn perf_stats(&self) -> PerfStats {
        self.stats.lock().map(|s| s.clone()).unwrap_or_default()
    }

    /// While the agent clicks, the bar lets clicks through, so it never covers what she's clicking.
    pub fn passthrough(&self, on: bool) {
        let wins = self.wins.lock().map(|w| w.clone()).unwrap_or_default();
        for h in wins {
            let h = HWND(h as *mut _);
            unsafe {
                let ex = GetWindowLongPtrW(h, GWL_EXSTYLE);
                let t = WS_EX_TRANSPARENT.0 as isize;
                SetWindowLongPtrW(h, GWL_EXSTYLE, if on { ex | t } else { ex & !t });
            }
        }
    }

    /// True while the mouse pointer is over one of the overlay's own pieces (mark, chips, bubbles, drawer, tab).
    pub fn under_cursor(&self) -> bool {
        use windows::Win32::Foundation::{POINT, RECT};
        use windows::Win32::UI::WindowsAndMessaging::{GetCursorPos, GetWindowRect, IsWindowVisible};
        let wins = self.wins.lock().map(|w| w.clone()).unwrap_or_default();
        let hot = self.hot.lock().map(|h| h.clone()).unwrap_or_default();
        let mut p = POINT::default();
        unsafe {
            if GetCursorPos(&mut p).is_err() {
                return false;
            }
            let inside = |r: &RECT| p.x >= r.left && p.x < r.right && p.y >= r.top && p.y < r.bottom;
            if let Some(&bar) = wins.first() {
                let (bar, mut at) = (HWND(bar as *mut _), RECT::default());
                if IsWindowVisible(bar).as_bool() && GetWindowRect(bar, &mut at).is_ok() {
                    let moved = |r: &RECT| RECT {
                        left: r.left + at.left,
                        top: r.top + at.top,
                        right: r.right + at.left,
                        bottom: r.bottom + at.top,
                    };
                    if hot.iter().map(moved).any(|r| inside(&r)) {
                        return true;
                    }
                }
            }
            if self.bub_hot.lock().ok().and_then(|b| *b).is_some_and(|r| inside(&r)) {
                return true;
            }
            // the bar's own window (the first one) counts only where something is drawn: the rectangles above
            wins.into_iter().skip(1).any(|h| {
                let h = HWND(h as *mut _);
                let mut r = RECT::default();
                IsWindowVisible(h).as_bool()
                    && GetWindowRect(h, &mut r).is_ok()
                    && p.x >= r.left
                    && p.x < r.right
                    && p.y >= r.top
                    && p.y < r.bottom
            })
        }
    }

    /// Slides the bar away and waits (up to a second) until it's gone.
    pub fn close(&self) {
        let _ = self.tx.send(Msg::Close);
        if let Some(rx) = self.done.lock().ok().and_then(|mut d| d.take()) {
            let _ = rx.recv_timeout(Duration::from_millis(1200));
        }
    }
}
