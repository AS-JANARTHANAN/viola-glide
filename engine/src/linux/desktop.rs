//! The Linux desktop as the agent uses it. All decisions are here: which window, whether it may be touched, whether an
//! element is still the same one, whether a click would land in the right window, and when to stop because the user is
//! there. The computer itself is behind [`Machine`], so this is tested with a made-up one.

use std::time::{Duration, Instant};

use super::input::{self, Op};
use super::keys::Layout;
use super::tree::{self, role, state, Info, Node, Obj, Source, Tab, Unreadable};
use super::watch::Watch;
use super::windows::{self, Rect, Win};
use super::{launch, rules};
use crate::action::{Action, TabsOp, WindowOp};
use crate::agent::Desktop;
use crate::gates::{self, Verdict};
use crate::screen::{tidy, Screen};

/// Longest text typed in one action.
pub const MAX_TYPE_CHARS: usize = 1000;

/// What came of pressing something through the accessibility service.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Pressed {
    Yes,
    /// Nothing there to press: a real click may be tried.
    No,
    /// The app was asked but didn't answer in time. It may have done it, so it is never asked twice.
    Unclear,
}

/// The keyboard as it is right now.
#[derive(Debug, Clone, Default)]
pub struct Keyboard {
    pub layout: Layout,
    pub caps: bool,
    /// The user holds Shift, Ctrl, Alt, Super or a mouse button.
    pub held: bool,
}

/// The computer: display server, accessibility service and programs.
pub trait Machine: Source {
    /// All open windows, top first.
    fn windows(&mut self) -> Vec<Win>;
    fn front(&mut self) -> Option<u32>;
    fn activate(&mut self, id: u32);
    fn minimize(&mut self, id: u32);
    fn maximize(&mut self, id: u32);
    fn show_desktop(&mut self);
    /// Starts the clock for one read.
    fn begin_read(&mut self);
    /// Asks the app to press it, by a press-like action only.
    fn press(&mut self, o: &Obj) -> Pressed;
    fn set_text(&mut self, o: &Obj, text: &str) -> bool;
    fn append_text(&mut self, o: &Obj, text: &str) -> bool;
    fn focus(&mut self, o: &Obj) -> bool;
    fn pointer(&mut self) -> (i32, i32);
    /// Moves the pointer and says which window it is over then.
    fn point(&mut self, x: i32, y: i32) -> Option<u32>;
    fn keyboard(&mut self) -> Result<Keyboard, String>;
    fn send(&mut self, ops: &[Op]) -> Result<(), String>;
    /// Starts a program with its arguments, without a shell.
    fn start(&mut self, args: &[String]) -> Result<(), String>;
    /// Opens a checked link, folder or document with the user's usual app for it.
    fn open(&mut self, what: &str) -> Result<(), String>;
    fn sleep(&mut self, time: Duration);
}

pub struct LinuxDesktop<M: Machine> {
    pub machine: M,
    pub watch: Watch,
    target: Option<u32>,
    /// Set by `pin`: stay with this app even when another window comes to the front.
    pinned: Option<String>,
    frame: Option<Obj>,
    nodes: Vec<Node>,
    /// Bring the window to the front before acting in it, so the user sees what happens.
    pub takeover: bool,
    /// Click with the real mouse instead of asking the app to press.
    pub real_mouse: bool,
    pub settle: Duration,
}

fn gone(n: usize) -> String {
    format!("No element {n} on the last screen; read again.")
}

/// A typing that was stopped part way goes on from where it stopped.
fn still_to_type<'a>(have: &str, text: &'a str) -> &'a str {
    let have = have.trim_end_matches(['\r', '\n']);
    let least = 8.min(text.chars().count());
    let ends = text.char_indices().map(|(i, _)| i).skip(1).chain([text.len()]).collect::<Vec<_>>();
    ends.into_iter()
        .rev()
        .find(|&e| text[..e].chars().count() >= least && have.ends_with(&text[..e]))
        .map_or(text, |e| &text[e..])
}

impl<M: Machine> LinuxDesktop<M> {
    pub fn new(machine: M, watch: Watch) -> Self {
        LinuxDesktop {
            machine,
            watch,
            target: None,
            pinned: None,
            frame: None,
            nodes: Vec::new(),
            takeover: false,
            real_mouse: false,
            settle: Duration::from_millis(700),
        }
    }

    /// Work in the first window of `app`.
    pub fn pin(&mut self, app: &str) -> Result<(), String> {
        let all = self.machine.windows();
        let w = *windows::of(&all, app).first().ok_or_else(|| format!("No open window matches '{app}'."))?;
        self.target = Some(w.id);
        self.pinned = Some(app.into());
        Ok(())
    }

    /// The window being worked in, looked up again.
    fn target(&mut self) -> Result<Win, String> {
        let id = self.target.ok_or("No window to work in.")?;
        self.machine
            .windows()
            .into_iter()
            .find(|w| w.id == id)
            .ok_or_else(|| "The window has closed.".into())
    }

    /// The same, if Viola may touch what is in it at this moment.
    fn usable(&mut self) -> Result<Win, String> {
        let w = self.target()?;
        if w.verdict().is_allowed() {
            Ok(w)
        } else {
            Err("Window unavailable or protected.".into())
        }
    }

    /// The window last read.
    pub fn window_id(&self) -> Option<u32> {
        self.target
    }

    pub fn target_name(&mut self) -> String {
        match self.usable() {
            Ok(w) => format!("{} ({})", tidy(&w.title, 60), w.friendly()),
            Err(_) => "(hidden window)".into(),
        }
    }

    pub fn snapshot(&mut self) -> Screen {
        self.machine.begin_read();
        self.nodes.clear();
        self.frame = None;
        let all = self.machine.windows();
        if let Some(app) = self.pinned.clone() {
            if !all.iter().any(|w| Some(w.id) == self.target) {
                match windows::of(&all, &app).first() {
                    Some(w) => self.target = Some(w.id),
                    None => return Screen::closed(&app),
                }
            }
        }
        let front = self.machine.front();
        let Some(w) = windows::pick(&all, front, self.target, self.pinned.is_some()).cloned() else {
            return Screen { header: vec!["Window: none is open".into()], ..Screen::default() };
        };
        self.target = Some(w.id);
        let others = windows::others_line(&all, w.id);
        let hidden = |why: Verdict| Screen {
            app: w.app(),
            header: vec!["Window: (hidden)".into(), why.message(), others.clone()],
            ..Screen::default()
        };
        if !w.verdict().is_allowed() {
            return hidden(w.verdict());
        }
        let mut header = vec![format!("Window: {} ({})", tidy(&w.title, 90), w.friendly()), others.clone()];
        let siblings = all.iter().filter(|o| o.owner == w.owner && !o.furniture).count();
        let read = tree::frame_of(&mut self.machine, &w, siblings).and_then(|frame| {
            let mut root = frame.clone();
            if w.is_browser() {
                let (tabs, page) = tree::browser(&mut self.machine, &frame);
                if !tabs.is_empty() {
                    header.push(tree::tabs_line(&tabs));
                }
                if let Some(page) = page {
                    if let Some(url) = self.machine.page_url(&page).filter(|u| !u.is_empty()) {
                        header.push(format!("Page: {}", tidy(&url, 120)));
                    }
                    root = page;
                }
            }
            tree::read(&mut self.machine, &root).map(|r| (frame, r))
        });
        // The page may have turned into a sign-in while it was read.
        let now = self.machine.windows().into_iter().find(|x| x.id == w.id);
        if let Some(v) = now.map(|n| n.verdict()).filter(|v| !v.is_allowed()) {
            return hidden(v);
        }
        match read {
            Ok((frame, r)) => {
                self.frame = Some(frame);
                self.nodes = r.nodes;
                Screen { app: w.app(), title: w.title, header, elements: r.elements, truncated: r.truncated }
            }
            Err(Unreadable::Private) => hidden(Verdict::Sensitive),
            Err(Unreadable::Terminal) => hidden(Verdict::Blocked(w.app())),
            Err(Unreadable::NotFound) => {
                header.push("(this app doesn't say what is in its window, so it can't be read)".into());
                Screen { app: w.app(), title: w.title, header, ..Screen::default() }
            }
        }
    }

    // --- checks before acting ---

    /// Element `n`, if the app still has the same thing there: a list that moved must not put "Delete" under a tap
    /// that was meant for "Open".
    fn node(&mut self, n: usize) -> Result<(Node, Info), String> {
        let node = n.checked_sub(1).and_then(|i| self.nodes.get(i)).cloned().ok_or_else(|| gone(n))?;
        let now = self.machine.info(&node.obj).ok_or_else(|| gone(n))?;
        let same = now.role == node.info.role
            && now.name == node.info.name
            && now.description == node.info.description
            && now.shows();
        if !same {
            return Err(format!("Element {n} (\"{}\") has changed or gone; read again.", node.name));
        }
        Ok((node, now))
    }

    /// Brings the target to the front, but never takes the screen away from the user in another window.
    fn take_input(&mut self) -> Result<Win, String> {
        let w = self.usable()?;
        let front = self.machine.front();
        if front == Some(w.id) {
            return Ok(w);
        }
        let all = self.machine.windows();
        if let Some(f) = all.iter().find(|x| Some(x.id) == front && x.owner != w.owner && !x.is_bystander()) {
            let name = if f.verdict().is_allowed() { f.friendly() } else { "another window".into() };
            return Err(format!(
                "Paused: you're using {name} right now, and this step needs {} in front. The agent won't take the \
                 screen from you; bring that window back or let it continue later.",
                w.friendly()
            ));
        }
        self.machine.activate(w.id);
        for _ in 0..40 {
            if self.machine.front() == Some(w.id) {
                return self.usable();
            }
            self.machine.sleep(Duration::from_millis(25));
        }
        Err(format!("Couldn't bring {} to the front.", w.friendly()))
    }

    /// The keyboard, once the user has let go of it.
    fn keyboard(&mut self) -> Result<Keyboard, String> {
        for _ in 0..20 {
            let k = self.machine.keyboard()?;
            if !k.held {
                return Ok(k);
            }
            self.machine.sleep(Duration::from_millis(50));
        }
        Err("Paused: the user is holding a key or mouse button.".into())
    }

    /// Where an element is on the screen now.
    fn spot(&mut self, i: &Info, w: &Win) -> Result<Rect, String> {
        let frame = self.frame.clone().and_then(|f| self.machine.info(&f)).and_then(|f| f.rect);
        i.rect
            .zip(frame)
            .and_then(|(r, f)| tree::place(r, f, w.rect))
            .ok_or_else(|| "The app doesn't say where that is on the screen, so it wasn't clicked.".into())
    }

    /// Puts the pointer on a point, only if the target is what is under it there.
    fn aim(&mut self, (x, y): (i32, i32), w: &Win) -> Result<(), String> {
        let inside = x >= w.rect[0] && y >= w.rect[1] && x < w.rect[0] + w.rect[2] && y < w.rect[1] + w.rect[3];
        let under = if inside { self.machine.point(x, y) } else { None };
        if under == Some(w.id) {
            return Ok(());
        }
        let all = self.machine.windows();
        let over = all.iter().find(|o| Some(o.id) == under);
        // A menu or list that this program itself opened over its window is part of it.
        if over.is_some_and(|o| o.owner.is_some() && o.owner == w.owner && o.furniture) {
            return Ok(());
        }
        let name = match over {
            Some(o) if o.verdict().is_allowed() => o.friendly(),
            _ => "something else".into(),
        };
        Err(format!("Not done: {name} is covering that spot, and the agent won't click through it."))
    }

    /// Does something with the mouse, then puts the user's pointer back.
    fn with_mouse(&mut self, act: impl FnOnce(&mut Self) -> Result<(), String>) -> Result<(), String> {
        let (x, y) = self.machine.pointer();
        let r = act(self);
        self.machine.point(x, y);
        r
    }

    fn click(&mut self, i: &Info) -> Result<(), String> {
        let w = self.take_input()?;
        self.keyboard()?;
        let r = self.spot(i, &w)?;
        self.with_mouse(|d| {
            d.aim((r[0] + r[2] / 2, r[1] + r[3] / 2), &w)?;
            d.machine.send(&input::click())
        })
    }

    // --- actions ---

    fn tap(&mut self, n: usize, approved: bool) -> Result<(), String> {
        let (node, now) = self.node(n)?;
        if matches!(node.kind, "radio" | "item" | "tab") {
            gates::check_select(&node.name, approved)?;
        } else {
            gates::check_tap(&node.name, approved)?;
        }
        let w = self.usable()?;
        rules::check_file_tap(&w.names, &node.name)?;
        if node.kind != "text" && now.greyed_out() {
            return Err(format!("\"{}\" is greyed out, so it can't be pressed now.", node.name));
        }
        if self.takeover {
            self.take_input()?;
        }
        if !self.real_mouse && !matches!(node.kind, "field" | "doc") {
            match self.machine.press(&node.obj) {
                Pressed::Yes | Pressed::Unclear => return Ok(()),
                Pressed::No => {}
            }
        }
        self.click(&now)
    }

    fn type_into(&mut self, n: usize, text: &str) -> Result<(), String> {
        let (node, now) = self.node(n)?;
        for a in node.about.iter().chain([&node.name]) {
            gates::check_type(a, node.password || now.role == role::PASSWORD)?;
        }
        let w = self.usable()?;
        rules::check_line(&w.names, text)?;
        if !matches!(node.kind, "field" | "doc" | "dropdown") {
            return Err(format!(
                "Refused: element {n} (\"{}\") isn't a text field; type only into [field] or [doc] elements.",
                node.name
            ));
        }
        let total = text.chars().count();
        if total > MAX_TYPE_CHARS {
            return Err(format!(
                "Refused: {total} characters is too long to type at once (max {MAX_TYPE_CHARS}); split it."
            ));
        }
        if self.takeover {
            self.take_input()?;
        }
        let document = node.kind == "doc";
        let mut text = text;
        if document {
            let have = self.machine.text(&node.obj, -1).unwrap_or_default();
            text = still_to_type(&have, text);
            if text.is_empty() {
                return Ok(());
            }
            if self.machine.append_text(&node.obj, text) && self.ends_with(&node.obj, text) {
                return Ok(());
            }
            // It may have taken part of it: go on from there.
            let have = self.machine.text(&node.obj, -1).unwrap_or_default();
            text = still_to_type(&have, text);
            if text.is_empty() {
                return Ok(());
            }
        } else if self.machine.set_text(&node.obj, text) && self.machine.text(&node.obj, -1).as_deref() == Some(text) {
            return Ok(());
        }
        let w = self.take_input()?;
        self.keyboard()?;
        if !self.machine.focus(&node.obj) {
            self.click(&now)?;
        }
        self.machine.sleep(Duration::from_millis(150));
        self.focused(&node.obj)?;
        let k = self.keyboard()?;
        let start = if document {
            let end = k.layout.codes(0xff57).first().copied().ok_or("This keyboard layout has no End key.")?;
            let ctrl = k.layout.codes(super::keys::CONTROL).first().copied().ok_or("There is no Ctrl key.")?;
            vec![
                Op::Key { code: ctrl, down: true },
                Op::Key { code: end, down: true },
                Op::Key { code: end, down: false },
                Op::Key { code: ctrl, down: false },
            ]
        } else {
            input::chord(&k.layout, "ctrl+a")?
        };
        self.machine.send(&start)?;
        self.type_paced(&node.obj, w.id, text, &k)
    }

    fn ends_with(&mut self, o: &Obj, text: &str) -> bool {
        self.machine.text(o, -1).is_some_and(|t| t.trim_end_matches('\n').ends_with(text.trim_end_matches('\n')))
    }

    fn focused(&mut self, o: &Obj) -> Result<(), String> {
        if self.machine.info(o).is_some_and(|i| i.is(state::FOCUSED)) {
            return Ok(());
        }
        Err("Couldn't put the keyboard into that field, so nothing more was typed.".into())
    }

    /// One character at a time. Stops at once when the user does anything, or the keyboard no longer goes into this
    /// field: the rest would land somewhere else.
    fn type_paced(&mut self, o: &Obj, window: u32, text: &str, k: &Keyboard) -> Result<(), String> {
        let (started, total, mut borrowed) = (Instant::now(), text.chars().count(), 0);
        for (i, c) in text.chars().enumerate() {
            if i > 0 {
                self.machine.sleep(Duration::from_millis(15));
            }
            if self.watch.stop_requested() || self.watch.since(started) {
                return Err(format!(
                    "Paused: the user pressed a key or clicked, so typing stopped after {i} of {total} characters."
                ));
            }
            if self.machine.front() != Some(window) {
                return Err(format!(
                    "Typing stopped after {i} of {total} characters: another window came in front."
                ));
            }
            if i % 8 == 0 {
                self.focused(o).map_err(|e| format!("{e} ({i} of {total} characters)"))?;
            }
            let ops = input::character(&k.layout, c, k.caps, &mut borrowed)?;
            self.machine.send(&ops)?;
        }
        Ok(())
    }

    fn key(&mut self, keys: &str) -> Result<(), String> {
        gates::key_sequence(keys)?;
        self.take_input()?;
        if keys.trim().eq_ignore_ascii_case("enter") {
            // Enter presses the button that has the keyboard, so it needs the same yes as a tap.
            let risky: Vec<Node> = self.nodes.iter().filter(|n| gates::needs_approval(&n.name)).cloned().collect();
            for n in risky.iter().filter(|n| matches!(n.kind, "button" | "menu" | "link")) {
                if self.machine.info(&n.obj).is_some_and(|i| i.is(state::FOCUSED)) {
                    gates::check_tap(&n.name, false)?;
                }
            }
        }
        let k = self.keyboard()?;
        self.machine.send(&input::chord(&k.layout, keys)?)
    }

    fn scroll(&mut self, down: bool, notches: u32) -> Result<(), String> {
        let w = self.take_input()?;
        self.keyboard()?;
        self.with_mouse(|d| {
            d.aim(w.center(), &w)?;
            d.machine.send(&input::wheel(down, notches))
        })
    }

    fn drag(&mut self, n: usize, to: usize) -> Result<(), String> {
        let w = self.usable()?;
        rules::check_drag(&w.names)?;
        let (_, a) = self.node(n)?;
        let (_, b) = self.node(to)?;
        let w = self.take_input()?;
        self.keyboard()?;
        let middle = |r: Rect| (r[0] + r[2] / 2, r[1] + r[3] / 2);
        let (a, b) = (middle(self.spot(&a, &w)?), middle(self.spot(&b, &w)?));
        self.with_mouse(|d| {
            d.aim(b, &w)?;
            d.aim(a, &w)?;
            d.machine.send(&input::drag(a, b))
        })
    }

    fn window(&mut self, what: WindowOp, app: &str) -> Result<(), String> {
        if what == WindowOp::ShowDesktop {
            self.machine.show_desktop();
            return Ok(());
        }
        let all = self.machine.windows();
        let found: Vec<Win> = if app.trim().is_empty() {
            let id = self.target.or_else(|| self.machine.front());
            all.iter().filter(|w| Some(w.id) == id).cloned().collect()
        } else {
            windows::of(&all, app).into_iter().cloned().collect()
        };
        let Some(w) = found.first() else {
            return Err(format!("No open window matches '{app}'."));
        };
        match what {
            WindowOp::Minimize => {
                for w in &found {
                    self.machine.minimize(w.id);
                }
                return Ok(());
            }
            WindowOp::Maximize => self.machine.maximize(w.id),
            WindowOp::Front | WindowOp::ShowDesktop => {}
        }
        if w.verdict().is_allowed() {
            self.target = Some(w.id);
        }
        self.machine.activate(w.id);
        Ok(())
    }

    /// Waits for a window that `fits` and works in it.
    fn wait_for(&mut self, seconds: u64, fits: impl Fn(&Win) -> bool) -> bool {
        for _ in 0..seconds * 4 {
            self.machine.sleep(Duration::from_millis(250));
            let all = self.machine.windows();
            if let Some(w) = all.iter().find(|w| !w.is_bystander() && !w.minimized && fits(w)) {
                self.target = Some(w.id);
                self.machine.activate(w.id);
                return true;
            }
        }
        false
    }

    fn open_app(&mut self, app: &str) -> Result<(), String> {
        gates::app_exe(app)?;
        let args = launch::find(app, &launch::folders(|k| std::env::var(k).ok()))?;
        let before = self.machine.windows();
        self.machine.start(&args)?;
        let known: Vec<u32> = before.iter().map(|w| w.id).collect();
        if self.wait_for(10, |w| !known.contains(&w.id)) {
            return Ok(());
        }
        // Some apps only bring their open window forward.
        let all = self.machine.windows();
        if let Some(w) = windows::of(&all, app).first() {
            self.target = Some(w.id);
            self.machine.activate(w.id);
            return Ok(());
        }
        Err(format!("{app} started but no window appeared yet."))
    }

    fn open_url(&mut self, url: &str) -> Result<(), String> {
        gates::check_url(url)?;
        self.machine.open(url.trim())?;
        self.wait_for(4, |w| w.is_browser());
        Ok(())
    }

    fn open_path(&mut self, path: &str) -> Result<(), String> {
        let home = std::env::var("HOME").unwrap_or_default();
        let real = rules::openable(path, &home)?;
        self.machine.open(&real.to_string_lossy())
    }

    fn tabs(&mut self, what: TabsOp, matching: &str) -> Result<(), String> {
        if what != TabsOp::Switch {
            return Err("On Linux only tabs switch works: switch to the tab, then use key ctrl+w.".into());
        }
        let w = self.usable()?;
        if !w.is_browser() {
            return Err("The window being worked in isn't a browser.".into());
        }
        let wanted = matching.trim().to_lowercase();
        self.machine.begin_read();
        let frame = tree::frame_of(&mut self.machine, &w, usize::MAX)
            .map_err(|_| "Couldn't read this browser's tabs.".to_string())?;
        let (tabs, _) = tree::browser(&mut self.machine, &frame);
        let tab: &Tab = tabs
            .iter()
            .find(|t| !wanted.is_empty() && !gates::is_private_title(&t.name) && t.name.to_lowercase().contains(&wanted))
            .ok_or_else(|| format!("No tab matches '{matching}'."))?;
        if self.machine.press(&tab.obj) != Pressed::No {
            return Ok(());
        }
        let i = self.machine.info(&tab.obj).ok_or("That tab has gone.")?;
        self.frame = Some(frame);
        self.click(&i)
    }
}

impl<M: Machine> Desktop for LinuxDesktop<M> {
    fn read(&mut self) -> Screen {
        self.snapshot()
    }

    fn perform(&mut self, action: &Action, approved: bool) -> Result<(), String> {
        if self.watch.stop_requested() {
            return Err("stopped by the user".into());
        }
        match action {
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
            Action::Tabs { what, matching, .. } => self.tabs(*what, matching),
            Action::Done { .. } | Action::Ask { .. } | Action::Confirm { .. } => Err("not a desktop action".into()),
        }?;
        let pause = match action {
            Action::Wait | Action::OpenPath { .. } => Duration::from_millis(1500),
            Action::OpenUrl { .. } => Duration::from_millis(2500),
            Action::OpenApp { .. } => Duration::from_millis(1000),
            _ => self.settle,
        };
        self.machine.sleep(pause);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::linux::input::tests::layout;
    use crate::linux::tree::tests::{obj, Fake};
    use crate::linux::watch::Press;
    use crate::linux::windows::tests::win;

    /// A made-up computer that writes down what was done to it.
    struct Pc {
        tree: Fake,
        windows: Vec<Win>,
        front: Option<u32>,
        under: Option<u32>,
        pressable: Pressed,
        takes_text: bool,
        held: bool,
        did: Vec<String>,
        /// Called while waiting, to change something in the middle of an action.
        meanwhile: Option<Box<dyn FnMut(usize)>>,
        naps: usize,
    }

    impl Source for Pc {
        fn frames(&mut self, pid: u32) -> Vec<Obj> {
            self.tree.frames(pid)
        }
        fn info(&mut self, o: &Obj) -> Option<Info> {
            self.tree.info(o)
        }
        fn children(&mut self, o: &Obj, max: usize) -> (Vec<Obj>, bool) {
            self.tree.children(o, max)
        }
        fn labels(&mut self, o: &Obj) -> Vec<String> {
            self.tree.labels(o)
        }
        fn placeholder(&mut self, o: &Obj) -> Option<String> {
            self.tree.placeholder(o)
        }
        fn text(&mut self, o: &Obj, max: i32) -> Option<String> {
            Source::text(&mut self.tree, o, max)
        }
        fn page_url(&mut self, o: &Obj) -> Option<String> {
            self.tree.page_url(o)
        }
        fn late(&self) -> bool {
            false
        }
    }

    impl Machine for Pc {
        fn windows(&mut self) -> Vec<Win> {
            self.windows.clone()
        }
        fn front(&mut self) -> Option<u32> {
            self.front
        }
        fn activate(&mut self, id: u32) {
            self.did.push(format!("activate {id}"));
            self.front = Some(id);
        }
        fn minimize(&mut self, id: u32) {
            self.did.push(format!("minimize {id}"));
        }
        fn maximize(&mut self, id: u32) {
            self.did.push(format!("maximize {id}"));
        }
        fn show_desktop(&mut self) {
            self.did.push("desktop".into());
        }
        fn begin_read(&mut self) {}
        fn press(&mut self, o: &Obj) -> Pressed {
            self.did.push(format!("press {}", o.path));
            self.pressable
        }
        fn set_text(&mut self, o: &Obj, text: &str) -> bool {
            if self.takes_text {
                self.did.push(format!("set {}={text}", o.path));
                self.tree.texts.insert(o.path.clone(), text.into());
            }
            self.takes_text
        }
        fn append_text(&mut self, o: &Obj, text: &str) -> bool {
            if self.takes_text {
                self.did.push(format!("append {}={text}", o.path));
                self.tree.texts.entry(o.path.clone()).or_default().push_str(text);
            }
            self.takes_text
        }
        fn focus(&mut self, o: &Obj) -> bool {
            for (p, i) in self.tree.info.iter_mut() {
                i.states &= !(1 << state::FOCUSED);
                if *p == o.path {
                    i.states |= 1 << state::FOCUSED;
                }
            }
            true
        }
        fn pointer(&mut self) -> (i32, i32) {
            (1, 2)
        }
        fn point(&mut self, x: i32, y: i32) -> Option<u32> {
            self.did.push(format!("point {x},{y}"));
            self.under
        }
        fn keyboard(&mut self) -> Result<Keyboard, String> {
            Ok(Keyboard { layout: layout(), caps: false, held: self.held })
        }
        fn send(&mut self, ops: &[Op]) -> Result<(), String> {
            let what = match ops {
                [Op::Button { button, .. }, ..] => format!("button {button}"),
                [Op::Move { .. }, ..] => "drag".into(),
                _ => format!("keys {}", ops.iter().filter(|o| matches!(o, Op::Key { down: true, .. })).count()),
            };
            self.did.push(what);
            Ok(())
        }
        fn start(&mut self, args: &[String]) -> Result<(), String> {
            self.did.push(format!("start {}", args.join(" ")));
            Ok(())
        }
        fn open(&mut self, what: &str) -> Result<(), String> {
            self.did.push(format!("open {what}"));
            Ok(())
        }
        fn sleep(&mut self, _time: Duration) {
            self.naps += 1;
            if let Some(f) = &mut self.meanwhile {
                f(self.naps);
            }
        }
    }

    const EDIT: u64 = 1 << state::EDITABLE;

    fn desk() -> LinuxDesktop<Pc> {
        let mut tree = Fake::default();
        tree.add("w", role::FRAME, 0, "Letter", [0, 0, 400, 300])
            .add("w/a", role::BUTTON, 0, "Next", [10, 10, 40, 20])
            .add("w/b", role::BUTTON, 0, "Delete", [60, 10, 40, 20])
            .add("w/c", role::ENTRY, EDIT, "City", [10, 40, 200, 20])
            .add("w/d", role::PASSWORD, EDIT, "Password", [10, 70, 200, 20])
            .add("w/e", role::BUTTON, 0, "Pay now", [10, 100, 60, 20])
            .add("w/f", role::TEXT, EDIT | 1 << state::MULTI_LINE, "Text", [10, 130, 300, 90])
            .text("w/f", "Dear all, ");
        let pc = Pc {
            tree,
            windows: vec![win(5, "gedit", "Letter"), win(6, "firefox", "News"), win(7, "xterm", "me@pc")],
            front: Some(5),
            under: Some(5),
            pressable: Pressed::Yes,
            takes_text: true,
            held: false,
            did: Vec::new(),
            meanwhile: None,
            naps: 0,
        };
        let mut d = LinuxDesktop::new(pc, Watch::default());
        d.snapshot();
        d
    }

    fn did(d: &mut LinuxDesktop<Pc>) -> Vec<String> {
        std::mem::take(&mut d.machine.did)
    }

    #[test]
    fn reads_presses_and_types() {
        let mut d = desk();
        let s = d.snapshot();
        assert_eq!(s.app, "gedit");
        assert!(s.text().contains("1 [button] Next") && s.text().contains("3 [field] City"), "{}", s.text());
        d.perform(&Action::Tap { n: 1 }, false).unwrap();
        d.perform(&Action::Type { n: 3, text: "Chennai".into() }, false).unwrap();
        d.perform(&Action::Type { n: 6, text: "hello".into() }, false).unwrap();
        assert_eq!(did(&mut d), ["press w/a", "set w/c=Chennai", "append w/f=hello"]);
        assert!(d.snapshot().text().contains("City = Chennai"));
        d.perform(&Action::Type { n: 6, text: "hello".into() }, false).unwrap();
        assert!(did(&mut d).is_empty(), "text that is already at the end isn't typed twice");
    }

    #[test]
    fn the_gates_hold() {
        let mut d = desk();
        for (n, approved) in [(2, false), (5, false), (5, true), (1, true)] {
            assert!(d.perform(&Action::Tap { n }, approved).is_err(), "{n} {approved}");
        }
        assert!(d.perform(&Action::Type { n: 4, text: "x".into() }, false).is_err(), "a password field");
        assert!(d.perform(&Action::Type { n: 1, text: "x".into() }, false).is_err(), "not a field");
        assert!(d.perform(&Action::Key { keys: "alt+f4".into() }, false).is_err());
        assert!(d.perform(&Action::OpenUrl { url: "file:///etc/passwd".into() }, false).is_err());
        assert!(d.perform(&Action::OpenApp { app: "xterm".into() }, false).is_err());
        assert!(d.perform(&Action::Tap { n: 99 }, false).is_err());
        assert!(did(&mut d).is_empty(), "nothing was touched");
        d.perform(&Action::Tap { n: 2 }, true).unwrap();
        assert_eq!(did(&mut d), ["press w/b"], "after the user's yes");
    }

    #[test]
    fn enter_on_a_risky_button_needs_the_yes_too() {
        let mut d = desk();
        d.machine.focus(&obj("w/b"));
        assert!(d.perform(&Action::Key { keys: "enter".into() }, false).is_err());
        assert!(did(&mut d).is_empty());
        d.machine.focus(&obj("w/c"));
        d.perform(&Action::Key { keys: "enter".into() }, false).unwrap();
        assert_eq!(did(&mut d), ["keys 1"]);
    }

    #[test]
    fn a_changed_element_is_not_pressed() {
        let mut d = desk();
        d.machine.tree.info.get_mut("w/a").unwrap().name = "Send".into();
        assert!(d.perform(&Action::Tap { n: 1 }, false).unwrap_err().contains("changed"));
        d.machine.tree.info.get_mut("w/c").unwrap().role = role::PASSWORD;
        assert!(d.perform(&Action::Type { n: 3, text: "x".into() }, false).is_err());
        assert!(did(&mut d).is_empty());
    }

    #[test]
    fn private_and_blocked_windows_stay_closed() {
        let mut d = desk();
        d.machine.windows[0].title = "Sign in".into();
        assert!(d.perform(&Action::Tap { n: 1 }, false).is_err(), "it became private after the read");
        assert!(d.perform(&Action::Scroll { down: true, amount: crate::action::Amount::Normal }, false).is_err());
        let s = d.snapshot();
        assert!(s.elements.is_empty() && s.title.is_empty() && !s.text().contains("Sign in"), "{}", s.text());
        assert!(d.perform(&Action::Tap { n: 1 }, false).is_err());
        let mut d = desk();
        d.machine.windows[0].names = vec!["code".into()];
        d.pin("code").unwrap();
        assert!(d.snapshot().text().contains("BLOCKED"));
        assert!(did(&mut d).is_empty());
        let mut d = desk();
        d.machine.tree.add("w/t", role::TERMINAL, 0, "", [0, 0, 9, 9]).text("w/t", "secret output");
        let s = d.snapshot();
        assert!(s.text().contains("BLOCKED") && s.elements.is_empty(), "a terminal inside another app");
    }

    #[test]
    fn a_window_whose_accessible_name_is_private_is_hidden() {
        let mut d = desk();
        d.machine.tree.info.get_mut("w").unwrap().name = "Letter - Private Browsing".into();
        d.machine.windows.truncate(1);
        assert!(d.snapshot().text().contains("SENSITIVE"));
    }

    #[test]
    fn clicks_only_where_the_window_really_is() {
        let mut d = desk();
        d.machine.pressable = Pressed::No;
        d.perform(&Action::Tap { n: 1 }, false).unwrap();
        assert_eq!(did(&mut d), ["press w/a", "point 130,120", "button 1", "point 1,2"], "and the pointer goes back");
        d.machine.under = Some(6);
        let e = d.perform(&Action::Tap { n: 1 }, false).unwrap_err();
        assert!(e.contains("Firefox is covering"), "{e}");
        assert!(!did(&mut d).contains(&"button 1".to_string()));
        d.machine.under = None;
        assert!(d.perform(&Action::Tap { n: 1 }, false).is_err());
        d.machine.under = Some(5);
        d.machine.windows[0].rect = [0, 0, 900, 900];
        assert!(d.perform(&Action::Tap { n: 1 }, false).is_err(), "sizes disagree: no idea where it is");
        d.machine.pressable = Pressed::Unclear;
        did(&mut d);
        d.perform(&Action::Tap { n: 1 }, false).unwrap();
        assert_eq!(did(&mut d), ["press w/a"], "never pressed twice when the app is slow");
    }

    #[test]
    fn another_window_the_user_works_in_is_left_alone() {
        let mut d = desk();
        d.pin("gedit").unwrap();
        d.snapshot();
        d.takeover = true;
        d.machine.front = Some(6);
        let e = d.perform(&Action::Tap { n: 1 }, false).unwrap_err();
        assert!(e.starts_with("Paused") && e.contains("Firefox"), "{e}");
        assert!(did(&mut d).is_empty());
        d.machine.front = Some(7);
        d.perform(&Action::Tap { n: 1 }, false).unwrap();
        assert_eq!(did(&mut d), ["activate 5", "press w/a"], "the terminal she was started from is no obstacle");
        d.machine.held = true;
        assert!(d.perform(&Action::Key { keys: "enter".into() }, false).unwrap_err().starts_with("Paused"));
    }

    #[test]
    fn typing_by_keyboard_stops_for_the_user() {
        let mut d = desk();
        d.machine.takes_text = false;
        d.perform(&Action::Type { n: 3, text: "ab".into() }, false).unwrap();
        assert_eq!(did(&mut d), ["keys 2", "keys 1", "keys 1"], "Ctrl+A, then a and b");
        let watch = d.watch.clone();
        let from = d.machine.naps;
        d.machine.meanwhile = Some(Box::new(move |n| {
            if n == from + 5 {
                watch.saw(Press::Button(1), false, false, Instant::now() + Duration::from_millis(1));
            }
        }));
        let e = d.perform(&Action::Type { n: 3, text: "abababababab".into() }, false).unwrap_err();
        assert!(e.starts_with("Paused") && e.contains("of 12"), "{e}");
        assert!(did(&mut d).len() < 8);
    }

    #[test]
    fn after_esc_twice_nothing_happens_any_more() {
        let mut d = desk();
        let now = Instant::now();
        d.watch.saw(Press::Key(9), true, false, now);
        d.watch.saw(Press::Key(9), true, false, now);
        for a in [Action::Tap { n: 1 }, Action::OpenApp { app: "vlc".into() }, Action::Wait] {
            assert!(d.perform(&a, false).unwrap_err().contains("stopped"));
        }
        assert!(did(&mut d).is_empty());
    }

    #[test]
    fn windows_by_name() {
        let mut d = desk();
        d.perform(&Action::Window { what: WindowOp::Front, app: "firefox".into() }, false).unwrap();
        d.perform(&Action::Window { what: WindowOp::Minimize, app: "xterm".into() }, false).unwrap();
        d.perform(&Action::Window { what: WindowOp::ShowDesktop, app: String::new() }, false).unwrap();
        assert_eq!(did(&mut d), ["activate 6", "minimize 7", "desktop"], "a blocked app's frame may be moved");
        assert!(d.perform(&Action::Window { what: WindowOp::Front, app: "gimp".into() }, false).is_err());
        assert!(d.perform(&Action::Tabs { what: TabsOp::Close, keep: String::new(), matching: "x".into() }, false).is_err());
    }

    #[test]
    fn a_closed_pinned_app_is_not_replaced_by_another() {
        let mut d = desk();
        d.pin("gedit").unwrap();
        d.machine.windows.remove(0);
        d.machine.front = Some(6);
        assert!(d.snapshot().target_closed());
        let mut w = win(9, "gedit", "Letter");
        w.minimized = true;
        d.machine.windows.push(w);
        assert!(!d.snapshot().target_closed(), "it was opened again");
    }

    #[test]
    fn typing_goes_on_where_it_stopped() {
        assert_eq!(still_to_type("Notes\nViola typed th", "Viola typed this."), "is.");
        assert_eq!(still_to_type("Hello Vio", "Viola typed this."), "Viola typed this.");
        assert_eq!(still_to_type("ok", "ok"), "");
        assert_eq!(still_to_type("", "வணக்கம்"), "வணக்கம்");
    }
}
