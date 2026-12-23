//! Esc twice, and noticing the user take over: low-level keyboard and mouse hooks on a thread of their own.
//! They never swallow an event. Only the user's own presses, clicks and scrolls count: Windows marks all
//! synthesized input INJECTED, so the agent's own clicks and typing never do, and a click on Viola's own bar
//! isn't taking over. If the hook loop fails, everything stops (the safe side).

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::WindowsAndMessaging::{
    CallNextHookEx, GetMessageW, GetWindowThreadProcessId, SetWindowsHookExW, WindowFromPoint,
    KBDLLHOOKSTRUCT, LLKHF_INJECTED, LLMHF_INJECTED, MSG, MSLLHOOKSTRUCT, WH_KEYBOARD_LL,
    WH_MOUSE_LL,
};

const WM_KEYDOWN: u32 = 0x0100;
const WM_SYSKEYDOWN: u32 = 0x0104;
const WM_LBUTTONDOWN: u32 = 0x0201;
const WM_RBUTTONDOWN: u32 = 0x0204;
const WM_MBUTTONDOWN: u32 = 0x0207;
const WM_MOUSEWHEEL: u32 = 0x020A;
const WM_XBUTTONDOWN: u32 = 0x020B;
const WM_MOUSEHWHEEL: u32 = 0x020E;
const VK_ESCAPE: u32 = 0x1B;

/// Two Esc presses this close together stop everything.
pub const ESC_TWICE: Duration = Duration::from_millis(1200);

/// What the user did, as the hooks saw it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Event {
    Escape,
    Key,
    Click,
    Scroll,
}

impl Event {
    pub fn describe(self) -> &'static str {
        match self {
            Event::Escape | Event::Key => "typed on the keyboard",
            Event::Click => "clicked on the screen",
            Event::Scroll => "scrolled",
        }
    }
}

/// A keyboard hook message to an event: key presses only, never the agent's own (injected) input.
pub fn keyboard(wparam: u32, vk: u32, injected: bool) -> Option<Event> {
    if injected || !matches!(wparam, WM_KEYDOWN | WM_SYSKEYDOWN) {
        return None;
    }
    Some(if vk == VK_ESCAPE {
        Event::Escape
    } else {
        Event::Key
    })
}

/// A mouse hook message to an event: presses and scrolls; releases and moves don't count.
pub fn mouse(wparam: u32, injected: bool) -> Option<Event> {
    if injected {
        return None;
    }
    match wparam {
        WM_LBUTTONDOWN | WM_RBUTTONDOWN | WM_MBUTTONDOWN | WM_XBUTTONDOWN => Some(Event::Click),
        WM_MOUSEWHEEL | WM_MOUSEHWHEEL => Some(Event::Scroll),
        _ => None,
    }
}

/// What the hooks have seen so far.
#[derive(Debug, Default)]
pub struct Seen {
    /// The user's latest press or scroll.
    pub last: Option<Instant>,
    /// Not yet handled by the agent: the first thing they did since it last looked.
    pub pending: Option<Event>,
    esc: Option<Instant>,
    /// Esc twice, or the hooks were lost: stop everything.
    pub stop: bool,
}

impl Seen {
    pub fn observe(&mut self, e: Event, at: Instant) {
        self.last = Some(at);
        self.pending.get_or_insert(e);
        if e == Event::Escape {
            if self.esc.is_some_and(|t| at.duration_since(t) < ESC_TWICE) {
                self.stop = true;
            }
            self.esc = Some(at);
        }
    }
}

static SEEN: Mutex<Option<Seen>> = Mutex::new(None);
/// His own last left-button press (never an injected one): where and when. The answer buttons in Viola's bubble
/// take only these, so Viola's own clicks can never answer a question for him.
static REAL_PRESS: Mutex<Option<(Instant, i32, i32)>> = Mutex::new(None);

/// True when he himself (not injected input) pressed the left button near screen point (x, y) within `within`.
pub fn real_press_near(x: i32, y: i32, within: Duration) -> bool {
    REAL_PRESS
        .lock()
        .ok()
        .and_then(|p| *p)
        .is_some_and(|(at, px, py)| at.elapsed() <= within && (px - x).abs() <= 8 && (py - y).abs() <= 8)
}
static STARTED: AtomicBool = AtomicBool::new(false);

fn with<R>(f: impl FnOnce(&mut Seen) -> R) -> R {
    let mut g = SEEN.lock().unwrap_or_else(|p| p.into_inner());
    f(g.get_or_insert_with(Seen::default))
}

/// Installs the hooks (once). False if Windows refused them; Esc twice then falls back to polling.
pub fn start() -> bool {
    if STARTED.swap(true, Ordering::SeqCst) {
        return true;
    }
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::Builder::new()
        .name("viola-hooks".into())
        .spawn(move || unsafe {
            let inst = GetModuleHandleW(None).ok().map(|m| m.into());
            let kb = SetWindowsHookExW(WH_KEYBOARD_LL, Some(on_key), inst, 0);
            let ms = SetWindowsHookExW(WH_MOUSE_LL, Some(on_mouse), inst, 0);
            let ok = kb.is_ok() && ms.is_ok();
            let _ = tx.send(ok);
            if !ok {
                return;
            }
            let mut msg = MSG::default();
            loop {
                match GetMessageW(&mut msg, None, 0, 0).0 {
                    0 => break,
                    -1 => {
                        // Esc twice can no longer be seen: stop, the safe side.
                        with(|s| s.stop = true);
                        break;
                    }
                    _ => {}
                }
            }
        })
        .ok();
    let ok = rx.recv_timeout(Duration::from_secs(2)).unwrap_or(false);
    if !ok {
        STARTED.store(false, Ordering::SeqCst);
    }
    ok
}

/// True once the user pressed Esc twice (or the hooks died).
pub fn stop_requested() -> bool {
    with(|s| s.stop)
}

/// The same, once: for a takeover that stays on after one task was stopped.
pub fn take_stop() -> bool {
    with(|s| std::mem::take(&mut s.stop))
}

/// What the user did since the agent last asked, if anything; clears it.
pub fn take_user_input() -> Option<Event> {
    with(|s| s.pending.take())
}

/// True if the user pressed, clicked or scrolled after `t` (doesn't clear what's pending).
pub fn user_input_since(t: Instant) -> bool {
    with(|s| s.last.is_some_and(|l| l > t))
}

/// How long since the user last pressed or scrolled anything.
pub fn quiet_for() -> Duration {
    with(|s| s.last.map_or(Duration::MAX, |t| t.elapsed()))
}

unsafe extern "system" fn on_key(code: i32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    if code >= 0 {
        let k = &*(lp.0 as *const KBDLLHOOKSTRUCT);
        if let Some(e) = keyboard(wp.0 as u32, k.vkCode, k.flags.contains(LLKHF_INJECTED)) {
            with(|s| s.observe(e, Instant::now()));
        }
    }
    CallNextHookEx(None, code, wp, lp)
}

unsafe extern "system" fn on_mouse(code: i32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    if code >= 0 {
        let m = &*(lp.0 as *const MSLLHOOKSTRUCT);
        if wp.0 as u32 == WM_LBUTTONDOWN && m.flags & LLMHF_INJECTED == 0 {
            if let Ok(mut p) = REAL_PRESS.lock() {
                *p = Some((Instant::now(), m.pt.x, m.pt.y));
            }
        }
        if let Some(e) = mouse(wp.0 as u32, m.flags & LLMHF_INJECTED != 0) {
            if !on_our_window(WindowFromPoint(m.pt)) {
                with(|s| s.observe(e, Instant::now()));
            }
        }
    }
    CallNextHookEx(None, code, wp, lp)
}

/// Viola's own windows (the takeover bar): using them isn't taking over the screen.
unsafe fn on_our_window(h: HWND) -> bool {
    let mut pid = 0u32;
    GetWindowThreadProcessId(h, Some(&mut pid));
    pid == std::process::id()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_his_own_press_answers() {
        let now = Instant::now();
        *REAL_PRESS.lock().unwrap() = Some((now, 100, 200));
        assert!(real_press_near(104, 197, Duration::from_millis(400)));
        assert!(!real_press_near(130, 200, Duration::from_millis(400)), "somewhere else");
        if let Some(old) = now.checked_sub(Duration::from_secs(2)) {
            *REAL_PRESS.lock().unwrap() = Some((old, 100, 200));
            assert!(!real_press_near(100, 200, Duration::from_millis(400)), "too long ago");
        }
        *REAL_PRESS.lock().unwrap() = None;
        assert!(!real_press_near(100, 200, Duration::from_millis(400)), "no press of his at all");
    }

    #[test]
    fn only_the_users_presses_count() {
        assert_eq!(keyboard(WM_KEYDOWN, VK_ESCAPE, false), Some(Event::Escape));
        assert_eq!(keyboard(WM_SYSKEYDOWN, 0x12, false), Some(Event::Key));
        assert_eq!(
            keyboard(WM_KEYDOWN, 0x41, true),
            None,
            "the agent's own typing"
        );
        assert_eq!(keyboard(0x0101, 0x41, false), None, "a release");
        assert_eq!(mouse(WM_LBUTTONDOWN, false), Some(Event::Click));
        assert_eq!(mouse(WM_LBUTTONDOWN, true), None, "the agent's own click");
        assert_eq!(mouse(WM_MOUSEWHEEL, false), Some(Event::Scroll));
        assert_eq!(mouse(0x0200, false), None, "a bumped mouse");
        assert_eq!(mouse(0x0202, false), None, "a release");
    }

    #[test]
    fn escape_twice_stops_and_the_first_thing_done_is_kept() {
        let mut s = Seen::default();
        let t = Instant::now();
        s.observe(Event::Click, t);
        s.observe(Event::Escape, t + Duration::from_millis(100));
        assert!(!s.stop);
        s.observe(Event::Escape, t + Duration::from_millis(600));
        assert!(s.stop);
        assert_eq!(s.pending, Some(Event::Click));

        let mut slow = Seen::default();
        slow.observe(Event::Escape, t);
        slow.observe(Event::Escape, t + Duration::from_secs(2));
        assert!(!slow.stop, "two presses far apart aren't Esc twice");
    }
}
