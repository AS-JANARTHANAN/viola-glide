//! The Windows desktop through UI Automation: read the window as numbered text, act on its elements.
//!
//! Reading uses ONE cached `FindAll` query (visible elements of the roles we list, with their names, types,
//! password flags and values fetched in the same cross-process call) instead of walking the tree element
//! by element, which is what makes a full read take milliseconds rather than seconds.
//!
//! Acting prefers UIA patterns (Invoke, Toggle, SelectionItem, ExpandCollapse, Value): they work on windows that
//! are not in front and never move the mouse. Real mouse and keyboard input is the fallback.

use std::time::{Duration, Instant};
use uiautomation::controls::ControlType;
use uiautomation::inputs::{Keyboard, Mouse, MouseButton};
use uiautomation::patterns::{
    UIExpandCollapsePattern, UIInvokePattern, UIScrollPattern, UISelectionItemPattern,
    UITextPattern, UITogglePattern, UIValuePattern,
};
use uiautomation::types::{Handle, ScrollAmount, TreeScope, UIProperty};
use uiautomation::variants::Variant;
use uiautomation::{UIAutomation, UIElement};
use windows::Win32::Foundation::HWND;
use crate::action::{Action, TabsOp, WindowOp};
use crate::agent::Desktop;
use crate::gates;
use crate::screen::{tidy, Element, Screen};
use crate::win;

mod look;
mod opening;
mod press;
mod tabs;
mod typing;

pub use typing::*;

pub const MAX_NODES: usize = 150;
/// Windows the agent never works in, but which grab focus while it runs: its own terminal, the Claude app,
/// the taskbar. When one of these is in front, the agent keeps working in the window it was using.
const FOCUS_THIEVES: &[&str] = &[
    "",
    "windowsterminal.exe",
    "conhost.exe",
    "openconsole.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "claude.exe",
    "viola.exe",
    "violadesktop.exe",
];

struct Node {
    element: UIElement,
    name: String,
    password: bool,
    kind: ControlType,
}

pub struct WinDesktop {
    auto: UIAutomation,
    target: HWND,
    /// Set by `pin`: keep working in that window even if another one comes to the front.
    pinned: bool,
    /// The app named in `pin`, to find its window again if it is reopened.
    pinned_app: String,
    nodes: Vec<Node>,
    /// Pause after each action so the app can react (milliseconds), before the next read.
    pub settle_ms: u64,
    changes: Option<(u32, std::sync::mpsc::Receiver<Instant>)>,
    /// Take over the screen like a person: bring the window to the front, move the real mouse to each
    /// element and click, type with the keyboard. Off: press elements invisibly through UI Automation.
    pub takeover: bool,
    /// Viola's own cursor (on the overlay). When set, taking over works with it: it flies to each element
    /// and the element is pressed through UI Automation, so the user's real mouse is left alone. The real
    /// mouse is only the fallback, and it's put back where it was right after.
    pub cursor: Option<crate::overlay::Overlay>,
}

fn handle(h: HWND) -> Handle {
    Handle::from(h)
}

fn not_on_screen(n: usize) -> String {
    format!("No element {n} on the last screen; read again.")
}

impl WinDesktop {
    pub fn new() -> Result<Self, String> {
        win::init_dpi();
        let auto = UIAutomation::new().map_err(|e| format!("UI Automation unavailable: {e}"))?;
        Ok(WinDesktop {
            auto,
            target: HWND::default(),
            pinned: false,
            pinned_app: String::new(),
            nodes: Vec::new(),
            settle_ms: 700,
            changes: None,
            takeover: false,
            cursor: None,
        })
    }

    fn is_thief(h: HWND) -> bool {
        win::is_shell(h) || FOCUS_THIEVES.contains(&win::exe_of(h).as_str())
    }

    /// The window to work in: the one in front, unless something that isn't a place to work took focus.
    fn pick(&mut self) -> HWND {
        if self.pinned && win::is_window(self.target) {
            return self.target;
        }
        let fg = win::foreground();
        if !fg.is_invalid() && !Self::is_thief(fg) {
            self.target = fg;
        } else if !(win::is_window(self.target) && !win::is_minimized(self.target)) {
            self.target = win::real_windows()
                .into_iter()
                .find(|&h| !Self::is_thief(h))
                .unwrap_or(fg);
        }
        self.target
    }

    /// Work in the first window of `app` (exe or title match), bringing it to the front.
    pub fn pin(&mut self, app: &str) -> Result<(), String> {
        let h = win::windows_of(app)
            .into_iter()
            .next()
            .ok_or_else(|| format!("No open window matches '{app}'."))?;
        self.target = h;
        self.pinned = true;
        self.pinned_app = app.to_string();
        win::force_front(h);
        Ok(())
    }

    pub fn pin_exact(&mut self, h: HWND, focus: bool) -> Result<(), String> {
        if !crate::local::eligible(h) || (focus && !win::force_front(h)) {
            return Err("Target not available.".into());
        }
        self.target = h;
        self.pinned = true;
        self.pinned_app.clear();
        Ok(())
    }

    /// Name of the window being worked in.
    pub fn target_name(&self) -> String {
        format!(
            "{} ({})",
            tidy(&win::title_of(self.target), 60),
            win::app_name(self.target)
        )
    }

    /// Bring the target to the front: keyboard, wheel and mouse input go to the window in front.
    fn front(&self) {
        if win::is_window(self.target) && win::foreground() != self.target {
            win::force_front(self.target);
        }
    }

    fn node(&self, n: usize) -> Result<&Node, String> {
        n.checked_sub(1)
            .and_then(|i| self.nodes.get(i))
            .ok_or_else(|| not_on_screen(n))
    }

    // --- actions ---
}

impl Desktop for WinDesktop {
    fn read(&mut self) -> Screen {
        self.snapshot()
    }

    fn perform(&mut self, action: &Action, approved: bool) -> Result<(), String> {
        let operates = matches!(
            action,
            Action::Tap { .. }
                | Action::Type { .. }
                | Action::Drag { .. }
                | Action::Key { .. }
                | Action::Scroll { .. }
                | Action::Back
                | Action::Tabs { .. }
        );
        if operates && !crate::local::eligible(self.target) {
            return Err("Window unavailable or protected.".into());
        }
        let mut pid = 0;
        if operates && self.settle_ms > 0 {
            unsafe {
                windows::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId(
                    self.target,
                    Some(&mut pid),
                );
            }
            if self.changes.is_none() {
                self.changes = crate::local::listen(pid).map(|rx| (pid, rx));
            }
        }
        let started = Instant::now();
        if self.pinned
            && self.pinned_app.is_empty()
            && matches!(
                action,
                Action::OpenApp { .. }
                    | Action::OpenUrl { .. }
                    | Action::OpenPath { .. }
                    | Action::Window { .. }
            )
        {
            return Err(
                "Stay in the selected window. Ask the user to launch or switch apps separately."
                    .into(),
            );
        }
        let result = match action {
            Action::Tap { n } => self.tap(*n, approved),
            Action::Type { n, text } => self.type_into(*n, text),
            Action::Key { keys } => self.key(keys),
            Action::Scroll { down, amount } => self.scroll(*down, amount.notches()),
            Action::Drag { n, to } => self.drag(*n, *to),
            Action::Back => self.key("alt+left"),
            Action::Wait => Ok(()),
            Action::OpenUrl { url } => self.open_url(url),
            Action::OpenPath { path } => self.open_path(path),
            Action::OpenApp { app } => self.open_app(app),
            Action::Window { what, app } => self.window(*what, app),
            Action::Tabs {
                what,
                keep,
                matching,
            } => self.tabs(*what, keep, matching),
            Action::Done { .. } | Action::Ask { .. } | Action::Confirm { .. } => {
                Err("not a desktop action".into())
            }
        };
        result?;
        if let Some((observed, rx)) = &self.changes {
            if *observed == pid && operates {
                crate::local::wait(
                    rx,
                    started,
                    Duration::from_millis(self.settle_ms),
                    matches!(action, Action::Type { .. }),
                );
                return Ok(());
            }
        }
        let pause = match action {
            Action::Wait => 1500,
            Action::OpenUrl { .. } => 2500,
            Action::OpenPath { .. } => 1500,
            Action::OpenApp { .. } => 1000,
            _ => self.settle_ms,
        };
        std::thread::sleep(Duration::from_millis(pause));
        Ok(())
    }
}
