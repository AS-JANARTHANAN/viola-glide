//! An app's window as numbered lines, read through AT-SPI, the accessibility service that Linux screen readers use.
//! The service itself is behind [`Source`], so everything here is tested with made-up windows.

use std::collections::HashSet;

use super::windows::{Rect, Win};
use crate::gates;
use crate::screen::{tidy, Element};

pub const MAX_NODES: usize = 150;
/// Objects looked at in one read, listed or not.
const MAX_VISITED: usize = 3000;
const MAX_CHILDREN: usize = 300;
/// How much of a document's text the screen shows.
const DOC_PREVIEW: i32 = 400;

/// AT-SPI role numbers.
pub mod role {
    pub const ALERT: u32 = 2;
    pub const CHECK_BOX: u32 = 7;
    pub const COMBO_BOX: u32 = 11;
    pub const DIALOG: u32 = 16;
    pub const FILE_CHOOSER: u32 = 19;
    pub const FRAME: u32 = 23;
    pub const LABEL: u32 = 29;
    pub const LIST_ITEM: u32 = 32;
    pub const PAGE_TAB: u32 = 37;
    pub const PASSWORD: u32 = 40;
    pub const BUTTON: u32 = 43;
    pub const TABLE_CELL: u32 = 56;
    pub const TERMINAL: u32 = 60;
    pub const TEXT: u32 = 61;
    pub const TOGGLE_BUTTON: u32 = 62;
    pub const WINDOW: u32 = 69;
    pub const ENTRY: u32 = 79;
    pub const DOCUMENT_TEXT: u32 = 94;
    pub const DOCUMENT_WEB: u32 = 95;
    pub const SWITCH: u32 = 130;
}

/// AT-SPI state numbers (bits in `Info::states`).
pub mod state {
    pub const CHECKED: u32 = 4;
    pub const EDITABLE: u32 = 7;
    pub const ENABLED: u32 = 8;
    pub const FOCUSED: u32 = 12;
    pub const MULTI_LINE: u32 = 17;
    pub const PRESSED: u32 = 20;
    pub const SELECTED: u32 = 23;
    pub const SENSITIVE: u32 = 24;
    pub const SHOWING: u32 = 25;
    pub const VISIBLE: u32 = 30;
}

/// One accessible object: the app's address and its place in the app.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct Obj {
    pub bus: String,
    pub path: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Info {
    pub role: u32,
    pub states: u64,
    pub name: String,
    pub description: String,
    /// Within its window.
    pub rect: Option<Rect>,
}

impl Info {
    pub fn is(&self, state: u32) -> bool {
        self.states & (1 << state) != 0
    }
    pub fn shows(&self) -> bool {
        self.is(state::SHOWING) && self.is(state::VISIBLE)
    }
    pub fn greyed_out(&self) -> bool {
        !self.is(state::ENABLED) && !self.is(state::SENSITIVE)
    }
}

/// The accessibility service.
pub trait Source {
    /// The windows of the program with this process number.
    fn frames(&mut self, pid: u32) -> Vec<Obj>;
    fn info(&mut self, o: &Obj) -> Option<Info>;
    /// Up to `max` children, and whether there are more.
    fn children(&mut self, o: &Obj, max: usize) -> (Vec<Obj>, bool);
    /// Names of the labels that belong to a field.
    fn labels(&mut self, o: &Obj) -> Vec<String>;
    fn placeholder(&mut self, o: &Obj) -> Option<String>;
    /// Up to `max` characters of its text (all of it when negative).
    fn text(&mut self, o: &Obj, max: i32) -> Option<String>;
    /// The address of a web page.
    fn page_url(&mut self, o: &Obj) -> Option<String>;
    /// Time is up for this read.
    fn late(&self) -> bool;
}

/// Why a window can't be read.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Unreadable {
    /// No part of the accessibility service belongs to this window for certain.
    NotFound,
    /// There is a terminal in it.
    Terminal,
    /// It turned out to be a private window.
    Private,
}

/// A listed element, with what is needed to act on it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Node {
    pub obj: Obj,
    pub kind: &'static str,
    pub name: String,
    /// Everything that says what this is; the gates look at all of it.
    pub about: Vec<String>,
    pub password: bool,
    /// As it was read, to notice when the app has put something else there.
    pub info: Info,
}

#[derive(Debug, Clone, Default)]
pub struct Reading {
    pub elements: Vec<Element>,
    pub nodes: Vec<Node>,
    pub truncated: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Tab {
    pub obj: Obj,
    pub name: String,
    pub current: bool,
}

/// Where something is on the screen. The app says where it is inside its window, the display server says where the
/// window is; when the two disagree about the window's size, the place isn't known.
pub fn place(item: Rect, frame: Rect, win: Rect) -> Option<Rect> {
    let same_size = (frame[2] - win[2]).abs() <= 2 && (frame[3] - win[3]).abs() <= 2;
    if !same_size || item[2] <= 0 || item[3] <= 0 {
        return None;
    }
    Some([item[0] - frame[0] + win[0], item[1] - frame[1] + win[1], item[2], item[3]])
}

/// The accessible window that is this window for certain. One program can have a private and an ordinary window open,
/// so a guess would be a leak.
pub fn frame_of(s: &mut dyn Source, win: &Win, siblings: usize) -> Result<Obj, Unreadable> {
    let pid = win.owner.ok_or(Unreadable::NotFound)?.pid;
    let frames: Vec<(Obj, Info)> = s
        .frames(pid)
        .into_iter()
        .filter_map(|o| s.info(&o).map(|i| (o, i)))
        .filter(|(_, i)| {
            [role::FRAME, role::WINDOW, role::DIALOG, role::ALERT, role::FILE_CHOOSER].contains(&i.role)
        })
        .collect();
    let title = win.title.trim();
    let mut fits: Vec<&(Obj, Info)> = frames.iter().filter(|(_, i)| i.name.trim() == title).collect();
    if fits.is_empty() {
        // Some toolkits add the app's name to the title behind the accessible one.
        fits = frames.iter().filter(|(_, i)| !i.name.trim().is_empty() && title.starts_with(i.name.trim())).collect();
    }
    if fits.is_empty() && frames.len() == 1 && siblings == 1 {
        fits = frames.iter().collect();
    }
    if fits.len() > 1 {
        fits.retain(|(_, i)| {
            i.rect.is_some_and(|r| (r[2] - win.rect[2]).abs() <= 2 && (r[3] - win.rect[3]).abs() <= 2)
        });
    }
    match fits[..] {
        [(o, i)] if gates::is_private_title(&i.name) => {
            let _ = o;
            Err(Unreadable::Private)
        }
        [(o, _)] => Ok(o.clone()),
        _ => Err(Unreadable::NotFound),
    }
}

fn kind_of(i: &Info) -> Option<&'static str> {
    Some(match i.role {
        role::BUTTON | role::TOGGLE_BUTTON | 129 => "button",
        role::PASSWORD | role::ENTRY | 52 | 76 | 77 => "field",
        role::TEXT if !i.is(state::EDITABLE) => "text",
        role::TEXT if i.is(state::MULTI_LINE) => "doc",
        role::TEXT => "field",
        role::DOCUMENT_TEXT => "doc",
        88 => "link",
        8 | 33 | 35 | 45 | 59 => "menu",
        13 | 26 | role::LIST_ITEM => "item",
        role::PAGE_TAB => "tab",
        role::CHECK_BOX | role::SWITCH => "check",
        44 => "radio",
        role::COMBO_BOX => "dropdown",
        91 => "tree",
        role::TABLE_CELL | 90 => "row",
        role::LABEL | 73 | 81 | 83 | 85 | 101 | 105 | 111 | 116 => "text",
        10 | 47 | 57 | 58 => "header",
        _ => return None,
    })
}

/// An icon's name with its description when that says it does something risky ("trash" is "Delete message").
fn label(name: &str, description: &str) -> String {
    let (name, about) = (tidy(name, 70), tidy(description, 70));
    let speaks = |s: &str| s.chars().any(char::is_alphanumeric);
    if !speaks(&name) {
        return if speaks(&about) { about } else { String::new() };
    }
    if about != name && gates::needs_approval(&about) && !gates::needs_approval(&name) {
        return format!("{name} ({about})");
    }
    name
}

/// Is `l` the label of a field at `f`: to its left on the same line, or just above it?
fn beside(l: Rect, f: Rect) -> bool {
    let same_line = l[1] < f[1] + f[3] && f[1] < l[1] + l[3];
    let left = same_line && l[0] + l[2] <= f[0] + 8 && f[0] - (l[0] + l[2]) <= 200;
    let over = l[0] < f[0] + f[2] && f[0] < l[0] + l[2] && l[1] + l[3] <= f[1] + 4 && f[1] - (l[1] + l[3]) <= 40;
    left || over
}

/// The words inside a nameless button or row.
fn words_inside(s: &mut dyn Source, o: &Obj, depth: usize) -> String {
    let mut out = String::new();
    for c in s.children(o, 8).0 {
        let Some(i) = s.info(&c) else { continue };
        if !i.shows() || i.role == role::PASSWORD {
            continue;
        }
        let own = label(&i.name, &i.description);
        let own = if own.is_empty() && depth > 0 { words_inside(s, &c, depth - 1) } else { own };
        if !own.is_empty() {
            out = format!("{out} {own}");
        }
    }
    tidy(&out, 70)
}

fn own_text(s: &mut dyn Source, o: &Obj, max: i32) -> String {
    s.text(o, max).unwrap_or_default().replace('\u{fffc}', " ")
}

/// Read the elements under `root` in reading order.
pub fn read(s: &mut dyn Source, root: &Obj) -> Result<Reading, Unreadable> {
    let mut out = Reading::default();
    let mut names: HashSet<String> = HashSet::new();
    let mut last_label: Option<(String, Rect)> = None;
    let mut visited = 0;
    let (first, more) = s.children(root, MAX_CHILDREN);
    out.truncated = more;
    let mut stack: Vec<Obj> = first.into_iter().rev().collect();
    while let Some(o) = stack.pop() {
        visited += 1;
        if out.nodes.len() >= MAX_NODES || visited > MAX_VISITED || s.late() {
            out.truncated = true;
            break;
        }
        let Some(i) = s.info(&o) else { continue };
        if i.role == role::TERMINAL {
            return Err(Unreadable::Terminal);
        }
        if !i.shows() {
            continue;
        }
        let kind = kind_of(&i);
        let mut name = label(&i.name, &i.description);
        let mut value = String::new();
        let mut about = vec![name.clone(), tidy(&i.name, 200), tidy(&i.description, 200)];
        let password = i.role == role::PASSWORD;
        match kind {
            Some("field" | "dropdown") => {
                about.extend(s.labels(&o));
                about.extend(s.placeholder(&o));
                if let (Some((l, at)), Some(f)) = (&last_label, i.rect) {
                    if beside(*at, f) {
                        about.push(l.clone());
                    }
                }
                about = about.iter().map(|a| tidy(a, 70)).filter(|a| a.chars().any(char::is_alphanumeric)).collect();
                if name.is_empty() {
                    name = about.first().cloned().unwrap_or_default();
                }
                if kind == Some("field") {
                    value = if password || about.iter().any(|a| gates::is_secret_field(a, false)) {
                        "[password field: hidden]".into()
                    } else {
                        tidy(&own_text(s, &o, 200), 70)
                    };
                }
            }
            Some("doc") => {
                let t = own_text(s, &o, DOC_PREVIEW);
                let n = t.chars().count();
                value = if t.trim().is_empty() {
                    "(empty)".into()
                } else if n >= DOC_PREVIEW as usize {
                    format!("{} ... ({DOC_PREVIEW}+ characters)", tidy(&t, 160))
                } else {
                    format!("{} ({n} characters)", tidy(&t, 160))
                };
            }
            Some("text" | "item") if name.is_empty() => name = tidy(&own_text(s, &o, 200), 70),
            _ => {}
        }
        if name.is_empty() && matches!(kind, Some("button" | "link" | "check" | "radio" | "tab" | "menu" | "item" | "row" | "tree")) {
            name = words_inside(s, &o, 2);
            about.push(name.clone());
        }
        let listed = match kind {
            None => false,
            Some("field" | "doc") => true,
            Some("text") => !name.is_empty() && !names.contains(&name),
            Some(_) => !name.is_empty(),
        };
        if kind == Some("text") && !name.is_empty() {
            last_label = i.rect.map(|r| (name.clone(), r));
        }
        if let (true, Some(kind)) = (listed, kind) {
            names.insert(name.clone());
            let mut shown = kind.to_string();
            let chosen = i.is(state::SELECTED) || (kind == "radio" && i.is(state::CHECKED));
            if matches!(kind, "tab" | "item" | "radio" | "tree" | "row") && chosen {
                shown.push_str(" current");
            }
            if kind == "check" {
                shown.push_str(if i.is(state::CHECKED) { " on" } else { " off" });
            }
            if i.role == role::TOGGLE_BUTTON && (i.is(state::PRESSED) || i.is(state::CHECKED)) {
                shown.push_str(" on");
            }
            out.elements.push(Element { n: out.nodes.len() + 1, role: shown, name: name.clone(), value });
            out.nodes.push(Node { obj: o.clone(), kind, name, about, password, info: i.clone() });
        }
        // Rows and lists may hold more; a button or link is one thing, and a password field is never looked into.
        let whole = matches!(kind, Some("button" | "link" | "check" | "radio" | "field" | "doc" | "tab"));
        if whole || password {
            continue;
        }
        let (kids, more) = s.children(&o, MAX_CHILDREN);
        out.truncated |= more;
        stack.extend(kids.into_iter().rev());
    }
    Ok(out)
}

/// A browser window's tabs, and the page that shows.
pub fn browser(s: &mut dyn Source, frame: &Obj) -> (Vec<Tab>, Option<Obj>) {
    let (mut tabs, mut page) = (Vec::new(), None);
    let mut stack: Vec<Obj> = s.children(frame, MAX_CHILDREN).0.into_iter().rev().collect();
    let mut visited = 0;
    while let Some(o) = stack.pop() {
        visited += 1;
        if visited > MAX_VISITED || s.late() {
            break;
        }
        let Some(i) = s.info(&o).filter(Info::shows) else { continue };
        match i.role {
            role::DOCUMENT_WEB | 82 => page = page.or(Some(o)),
            role::PAGE_TAB => {
                if !i.name.trim().is_empty() {
                    tabs.push(Tab { obj: o, name: i.name.trim().into(), current: i.is(state::SELECTED) });
                }
            }
            _ => stack.extend(s.children(&o, MAX_CHILDREN).0.into_iter().rev()),
        }
    }
    (tabs, page)
}

/// The tabs for the model; private ones without their name.
pub fn tabs_line(tabs: &[Tab]) -> String {
    let names: Vec<String> = tabs
        .iter()
        .take(30)
        .enumerate()
        .map(|(i, t)| {
            let name = if gates::is_private_title(&t.name) { "(private tab)".into() } else { tidy(&t.name, 45) };
            format!("{} {name}{}", i + 1, if t.current { " [current]" } else { "" })
        })
        .collect();
    format!("Tabs ({}): {}", tabs.len(), names.join(" · "))
}

#[cfg(test)]
pub mod tests {
    use super::*;
    use crate::linux::windows::tests::win;
    use std::collections::HashMap;

    pub const ON: u64 =
        1 << state::SHOWING | 1 << state::VISIBLE | 1 << state::ENABLED | 1 << state::SENSITIVE;

    pub fn obj(path: &str) -> Obj {
        Obj { bus: ":1.7".into(), path: path.into() }
    }

    /// A made-up accessibility service. Children are the objects whose path is one part longer.
    #[derive(Default, Clone)]
    pub struct Fake {
        pub order: Vec<String>,
        pub info: HashMap<String, Info>,
        pub texts: HashMap<String, String>,
        pub labels: HashMap<String, String>,
        pub hints: HashMap<String, String>,
        pub url: Option<String>,
        pub asked: Vec<String>,
    }

    impl Fake {
        pub fn add(&mut self, path: &str, role: u32, extra: u64, name: &str, rect: Rect) -> &mut Self {
            self.order.push(path.into());
            let info = Info { role, states: ON | extra, name: name.into(), description: String::new(), rect: Some(rect) };
            self.info.insert(path.into(), info);
            self
        }
        pub fn text(&mut self, path: &str, text: &str) -> &mut Self {
            self.texts.insert(path.into(), text.into());
            self
        }
    }

    impl Source for Fake {
        fn frames(&mut self, _pid: u32) -> Vec<Obj> {
            self.order.iter().filter(|p| !p.contains('/')).map(|p| obj(p)).collect()
        }
        fn info(&mut self, o: &Obj) -> Option<Info> {
            self.info.get(&o.path).cloned()
        }
        fn children(&mut self, o: &Obj, max: usize) -> (Vec<Obj>, bool) {
            let all: Vec<Obj> = self
                .order
                .iter()
                .filter(|p| p.rsplit_once('/').is_some_and(|(up, _)| up == o.path))
                .map(|p| obj(p))
                .collect();
            (all.iter().take(max).cloned().collect(), all.len() > max)
        }
        fn labels(&mut self, o: &Obj) -> Vec<String> {
            self.labels.get(&o.path).cloned().into_iter().collect()
        }
        fn placeholder(&mut self, o: &Obj) -> Option<String> {
            self.hints.get(&o.path).cloned()
        }
        fn text(&mut self, o: &Obj, _max: i32) -> Option<String> {
            self.asked.push(o.path.clone());
            self.texts.get(&o.path).cloned()
        }
        fn page_url(&mut self, _o: &Obj) -> Option<String> {
            self.url.clone()
        }
        fn late(&self) -> bool {
            false
        }
    }

    const EDIT: u64 = 1 << state::EDITABLE;

    fn form() -> Fake {
        let mut f = Fake::default();
        f.add("w", role::FRAME, 0, "Form", [0, 0, 400, 300])
            .add("w/a", role::LABEL, 0, "Name:", [10, 10, 60, 20])
            .add("w/b", role::TEXT, EDIT, "", [80, 10, 200, 20])
            .text("w/b", "Ada")
            .add("w/c", role::LABEL, 0, "Enter the OTP", [10, 40, 60, 20])
            .add("w/d", role::ENTRY, EDIT, "", [80, 40, 200, 20])
            .text("w/d", "314159")
            .add("w/e", role::PASSWORD, EDIT, "Secret", [80, 70, 200, 20])
            .text("w/e", "hunter2")
            .add("w/f", role::BUTTON, 0, "Save", [10, 100, 60, 20])
            .add("w/g", role::CHECK_BOX, 1 << state::CHECKED, "Remember", [10, 130, 60, 20])
            .add("w/h", role::TEXT, EDIT | 1 << state::MULTI_LINE, "", [10, 160, 300, 80])
            .text("w/h", "Dear all");
        f
    }

    #[test]
    fn a_form_as_lines() {
        let mut f = form();
        let r = read(&mut f, &obj("w")).unwrap();
        let lines: Vec<String> = r.elements.iter().map(Element::line).collect();
        assert_eq!(
            lines,
            [
                "1 [text] Name:",
                "2 [field] Name: = Ada",
                "3 [text] Enter the OTP",
                "4 [field] Enter the OTP = [password field: hidden]",
                "5 [field] Secret = [password field: hidden]",
                "6 [button] Save",
                "7 [check on] Remember",
                "8 [doc]  = Dear all (8 characters)",
            ]
        );
        assert!(!f.asked.contains(&"w/e".into()) && !f.asked.contains(&"w/d".into()), "secrets aren't even asked for");
        assert!(r.nodes[4].password && r.nodes[3].about.contains(&"Enter the OTP".into()));
    }

    #[test]
    fn a_label_from_anywhere_guards_the_field() {
        for place in ["labels", "hints", "description"] {
            let mut f = Fake::default();
            f.add("w", role::FRAME, 0, "x", [0, 0, 9, 9]).add("w/a", role::ENTRY, EDIT, "Field 1", [0, 0, 5, 5]).text("w/a", "4711");
            match place {
                "labels" => drop(f.labels.insert("w/a".into(), "Card number".into())),
                "hints" => drop(f.hints.insert("w/a".into(), "PIN".into())),
                _ => f.info.get_mut("w/a").unwrap().description = "CVV".into(),
            }
            let r = read(&mut f, &obj("w")).unwrap();
            assert_eq!(r.elements[0].line(), "1 [field] Field 1 = [password field: hidden]", "{place}");
        }
    }

    #[test]
    fn hidden_parts_are_skipped_and_terminals_refused() {
        let mut f = form();
        f.info.get_mut("w/f").unwrap().states = 0;
        assert!(!read(&mut f, &obj("w")).unwrap().elements.iter().any(|e| e.name == "Save"));
        f.add("w/z", role::TERMINAL, 0, "", [0, 0, 1, 1]);
        assert_eq!(read(&mut f, &obj("w")).unwrap_err(), Unreadable::Terminal);
    }

    #[test]
    fn buttons_without_a_name_say_what_is_in_them() {
        let mut f = Fake::default();
        f.add("w", role::FRAME, 0, "x", [0, 0, 9, 9])
            .add("w/a", role::BUTTON, 0, "", [0, 0, 5, 5])
            .add("w/a/b", 39, 0, "", [0, 0, 5, 5])
            .add("w/a/b/c", role::LABEL, 0, "Delete", [0, 0, 5, 5])
            .add("w/t", role::BUTTON, 0, "trash", [0, 0, 5, 5])
            .add("w/n", role::BUTTON, 0, "\u{e001}", [0, 0, 5, 5]);
        f.info.get_mut("w/t").unwrap().description = "Delete message".into();
        let r = read(&mut f, &obj("w")).unwrap();
        let names: Vec<&str> = r.elements.iter().map(|e| e.name.as_str()).collect();
        assert_eq!(names, ["Delete", "trash (Delete message)"]);
    }

    #[test]
    fn long_windows_are_cut() {
        let mut f = Fake::default();
        f.add("w", role::FRAME, 0, "x", [0, 0, 9, 9]);
        for i in 0..200 {
            f.add(&format!("w/{i}"), role::BUTTON, 0, &format!("B{i}"), [0, 0, 5, 5]);
        }
        let r = read(&mut f, &obj("w")).unwrap();
        assert!(r.truncated && r.elements.len() == MAX_NODES);
        assert_eq!(r.elements[2].line(), "3 [button] B2");
    }

    #[test]
    fn only_the_right_window_of_a_program_is_read() {
        let mut w = win(7, "firefox", "News - Mozilla Firefox");
        w.rect = [50, 50, 400, 300];
        let mut f = Fake::default();
        f.add("p", role::FRAME, 0, "News - Mozilla Firefox Private Browsing", [0, 0, 400, 300]);
        assert_eq!(frame_of(&mut f, &w, 2), Err(Unreadable::NotFound), "only the private one is there");
        assert_eq!(frame_of(&mut f, &w, 1), Err(Unreadable::Private), "even as the only one");
        f.add("n", role::FRAME, 0, "News - Mozilla Firefox", [0, 0, 400, 300]);
        assert_eq!(frame_of(&mut f, &w, 2), Ok(obj("n")));
        f.add("m", role::FRAME, 0, "News - Mozilla Firefox", [0, 0, 400, 300]);
        assert_eq!(frame_of(&mut f, &w, 3), Err(Unreadable::NotFound), "two alike: no guessing");
        f.info.get_mut("m").unwrap().rect = Some([0, 0, 500, 300]);
        assert_eq!(frame_of(&mut f, &w, 3), Ok(obj("n")), "told apart by size");
        w.owner = None;
        assert_eq!(frame_of(&mut f, &w, 3), Err(Unreadable::NotFound));
    }

    #[test]
    fn places_on_the_screen() {
        assert_eq!(place([10, 20, 30, 10], [0, 0, 400, 300], [100, 50, 400, 300]), Some([110, 70, 30, 10]));
        assert_eq!(place([15, 25, 30, 10], [5, 5, 400, 300], [100, 50, 400, 300]), Some([110, 70, 30, 10]));
        assert_eq!(place([10, 20, 30, 10], [0, 0, 420, 330], [100, 50, 400, 300]), None, "sizes disagree");
        assert_eq!(place([10, 20, 0, 0], [0, 0, 400, 300], [100, 50, 400, 300]), None);
    }

    #[test]
    fn browser_tabs_and_page() {
        let mut f = Fake::default();
        f.add("w", role::FRAME, 0, "News", [0, 0, 9, 9])
            .add("w/s", 38, 0, "", [0, 0, 9, 1])
            .add("w/s/1", role::PAGE_TAB, 1 << state::SELECTED, "News", [0, 0, 5, 1])
            .add("w/s/2", role::PAGE_TAB, 0, "Bank account 99", [5, 0, 5, 1])
            .add("w/d", role::DOCUMENT_WEB, 0, "News", [0, 1, 9, 8])
            .add("w/d/t", role::PAGE_TAB, 0, "a tab in the page", [0, 1, 9, 8]);
        let (tabs, page) = browser(&mut f, &obj("w"));
        assert_eq!(page, Some(obj("w/d")));
        assert_eq!(tabs_line(&tabs), "Tabs (2): 1 News [current] · 2 (private tab)");
    }
}
