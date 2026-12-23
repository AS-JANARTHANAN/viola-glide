//! A made-up Linux desktop for the tests: a display server and an accessibility bus on local connections, both
//! showing the same little shopping app. They are strict: a request that is malformed or that a real server
//! wouldn't know is written down in `wrong`, and every test ends by checking that there was none.
//!
//! It shows that Viola's side speaks the protocols as documented and does the right thing with the answers. It can't
//! show how real apps, window managers and servers behave.
#![allow(dead_code)]

pub mod bus;
pub mod x;

use std::net::TcpStream;
use std::sync::{Arc, Mutex, MutexGuard};

use viola_agent::linux::access::{self, Access};
use viola_agent::linux::app::{self, Mine};
use viola_agent::linux::dbus::{places, Bus, Place};
use viola_agent::linux::pc::{Pc, System};
use viola_agent::linux::proc::Owner;
use viola_agent::linux::tree::{role, state};
use viola_agent::linux::watch::Watch;
use viola_agent::linux::x11::X;

pub const NOTES: u32 = 0x0060_0002;
pub const BANK: u32 = 0x0080_0002;
pub const TERMINAL: u32 = 0x00a0_0002;
pub const NOTES_PID: u32 = 4242;
pub const BANK_PID: u32 = 4300;
pub const TERMINAL_PID: u32 = 4400;
pub const COOKIE: &[u8] = b"0123456789abcdef";
/// Numbers of the input devices: the ones programs press with, and the user's own.
pub const TEST_POINTER: u16 = 4;
pub const TEST_KEYBOARD: u16 = 5;
pub const USER_DEVICE: u16 = 9;

pub struct Window {
    pub id: u32,
    /// The window manager's frame; the same as `id` for menus and overlays, which have none.
    pub frame: u32,
    /// The app's own part on the screen.
    pub rect: [i32; 4],
    pub title: String,
    pub class: &'static str,
    pub pid: u32,
    pub mapped: bool,
}

pub struct Widget {
    pub bus: &'static str,
    pub path: &'static str,
    pub parent: &'static str,
    pub role: u32,
    pub states: u64,
    pub name: String,
    pub rect: [i32; 4],
    pub text: Option<String>,
    /// Takes text through the accessibility service, not only from the keyboard.
    pub settable: bool,
    pub action: Option<&'static str>,
    /// Does what it is asked but answers much too late.
    pub slow: bool,
}

/// What the user does by themself once Viola has typed this many characters.
#[derive(Clone, Copy, PartialEq)]
pub enum User {
    Clicks,
    EscTwice,
}

#[derive(Default)]
pub struct World {
    /// Bottom first.
    pub windows: Vec<Window>,
    pub widgets: Vec<Widget>,
    pub active: u32,
    pub pointer: (i32, i32),
    pub down: Vec<u8>,
    pub button_down: bool,
    pub caps: bool,
    pub keymap: Vec<[u32; 2]>,
    pub focus: Option<&'static str>,
    pub all_selected: bool,
    pub typed: usize,
    pub interrupt: Option<(usize, User)>,
    /// What the app did.
    pub saved: Option<String>,
    pub deleted: usize,
    pub pressed: Vec<&'static str>,
    /// Every accessibility call as "path member", and every start or opening.
    pub calls: Vec<String>,
    pub started: Vec<String>,
    /// What a real server would have refused.
    pub wrong: Vec<String>,
    pub atoms: Vec<String>,
    pub clients: Vec<Arc<x::Client>>,
    pub without: Vec<&'static str>,
}

impl World {
    pub fn widget(&mut self, path: &str) -> &mut Widget {
        self.widgets.iter_mut().find(|w| w.path == path).unwrap_or_else(|| panic!("no {path}"))
    }

    pub fn text(&mut self, path: &str) -> String {
        self.widget(path).text.clone().unwrap_or_default()
    }

    pub fn set_text(&mut self, path: &str, text: &str) {
        self.widget(path).text = Some(text.into());
    }

    /// The app reacts to a press, however it came.
    pub fn press(&mut self, path: &'static str) {
        self.pressed.push(path);
        match path {
            "/notes/add" => {
                let item = self.text("/notes/item");
                let l = self.widget("/notes/list");
                l.name = format!("{} {item}", l.name).trim().into();
            }
            "/notes/save" => self.saved = Some(self.text("/notes/note")),
            "/notes/delete" => {
                self.deleted += 1;
                self.widget("/notes/list").name = "Items: none".into();
            }
            _ => {}
        }
    }

    pub fn focus(&mut self, path: &'static str) {
        for w in &mut self.widgets {
            w.states &= !(1 << state::FOCUSED);
        }
        self.widget(path).states |= 1 << state::FOCUSED;
        self.focus = Some(path);
        self.all_selected = false;
    }

    /// The top window at a point, seen from the top.
    pub fn window_at(&self, x: i32, y: i32) -> Option<&Window> {
        self.windows.iter().rev().find(|w| {
            let r = w.outer();
            w.mapped && x >= r[0] && y >= r[1] && x < r[0] + r[2] && y < r[1] + r[3]
        })
    }

    /// A mouse button goes down where the pointer is.
    pub fn click(&mut self) {
        let (x, y) = self.pointer;
        let Some((id, r)) = self.window_at(x, y).map(|w| (w.id, w.rect)) else { return };
        if id != NOTES {
            self.pressed.push("something else");
            return;
        }
        let hit = self.widgets.iter().find(|w| {
            let (l, t) = (r[0] + w.rect[0], r[1] + w.rect[1]);
            w.parent == "/notes" && x >= l && y >= t && x < l + w.rect[2] && y < t + w.rect[3]
        });
        if let Some((path, is_text)) = hit.map(|w| (w.path, w.text.is_some())) {
            if is_text {
                self.focus(path);
            }
            self.press(path);
        }
    }

    /// A key goes down; the app that has the keyboard looks up what is on it.
    pub fn key(&mut self, code: u8) {
        const SHIFT: u8 = 50;
        const CTRL: u8 = 37;
        let shift = self.down.contains(&SHIFT) as usize;
        let sym = self.keymap[code as usize - 8][shift];
        if self.down.contains(&CTRL) {
            self.all_selected |= sym == 'a' as u32;
            return;
        }
        let c = match sym {
            0x20..=0xff => char::from_u32(sym),
            0x0100_0000..=0x0110_ffff => char::from_u32(sym - 0x0100_0000),
            0xff0d => Some('\n'),
            _ => None,
        };
        if let (Some(c), Some(path), NOTES) = (c, self.focus, self.active) {
            let old = if std::mem::take(&mut self.all_selected) { String::new() } else { self.text(path) };
            self.set_text(path, &format!("{old}{c}"));
            self.typed += 1;
        }
    }

    pub fn wrong(&mut self, what: impl Into<String>) {
        self.wrong.push(what.into());
    }
}

impl Window {
    /// With the title bar.
    pub fn outer(&self) -> [i32; 4] {
        let r = self.rect;
        if self.frame == self.id {
            return r;
        }
        [r[0] - 4, r[1] - 24, r[2] + 8, r[3] + 28]
    }
}

#[derive(Clone)]
pub struct Sim(pub Arc<Mutex<World>>);

fn keymap() -> Vec<[u32; 2]> {
    let mut map = vec![[0, 0]; 248];
    let mut row = |first: usize, plain: &str, shifted: &str| {
        for (i, (a, b)) in plain.chars().zip(shifted.chars()).enumerate() {
            map[first - 8 + i] = [a as u32, b as u32];
        }
    };
    row(10, "1234567890-=", "!@#$%^&*()_+");
    row(24, "qwertyuiop[]", "QWERTYUIOP{}");
    row(38, "asdfghjkl;'", "ASDFGHJKL:\"");
    row(52, "zxcvbnm,./", "ZXCVBNM<>?");
    row(65, " ", " ");
    for (code, sym) in [(9, 0xff1b), (22, 0xff08), (23, 0xff09), (36, 0xff0d), (37, 0xffe3), (50, 0xffe1), (64, 0xffe9), (66, 0xffe5), (115, 0xff57), (133, 0xffeb)] {
        map[code - 8] = [sym, 0];
    }
    map
}

fn window(id: u32, rect: [i32; 4], title: &str, class: &'static str, pid: u32) -> Window {
    Window { id, frame: id - 1, rect, title: title.into(), class, pid, mapped: true }
}

impl Sim {
    /// The shopping app in front, a bank page in a browser and a terminal behind it.
    pub fn new() -> Sim {
        const ON: u64 = 1 << state::SHOWING | 1 << state::VISIBLE | 1 << state::ENABLED | 1 << state::SENSITIVE;
        const FIELD: u64 = ON | 1 << state::EDITABLE;
        let item = |path, role, states, name: &str, y, text: Option<&str>, settable, action| Widget {
            bus: ":1.7",
            path,
            parent: "/notes",
            role,
            states,
            name: name.into(),
            rect: [20, y, 200, 30],
            text: text.map(str::to_string),
            settable,
            action,
            slow: false,
        };
        let frame = |bus, path, name: &str, rect| Widget {
            bus,
            path,
            parent: "",
            role: role::FRAME,
            states: ON,
            name: name.into(),
            rect,
            text: None,
            settable: false,
            action: None,
            slow: false,
        };
        let mut inside = item("/bank/balance", role::LABEL, ON, "Balance 123456", 10, None, false, None);
        (inside.bus, inside.parent) = (":1.8", "/bank");
        Sim(Arc::new(Mutex::new(World {
            windows: vec![
                window(TERMINAL, [500, 300, 300, 200], "someone@pc: ~/secret-project", "xterm\0XTerm\0", TERMINAL_PID),
                window(BANK, [400, 200, 500, 400], "Sign in to My Bank 4711", "Navigator\0firefox\0", BANK_PID),
                window(NOTES, [100, 100, 400, 360], "Shopping", "shopping\0Shopping\0", NOTES_PID),
            ],
            widgets: vec![
                frame(":1.7", "/notes", "Shopping", [0, 0, 400, 360]),
                item("/notes/item", role::ENTRY, FIELD, "Item", 10, Some(""), true, None),
                item("/notes/add", role::BUTTON, ON, "Add", 50, None, false, Some("click")),
                item("/notes/list", role::LABEL, ON, "Items:", 90, None, false, None),
                item("/notes/note", role::ENTRY, FIELD, "Note", 130, Some("old"), false, None),
                item("/notes/save", role::BUTTON, ON, "Keep note", 170, None, false, None),
                item("/notes/secret", role::PASSWORD, FIELD, "Password", 210, Some("hunter2"), true, None),
                item("/notes/delete", role::BUTTON, ON, "Delete all", 250, None, false, Some("click")),
                item("/notes/pay", role::BUTTON, ON, "Pay now", 290, None, false, Some("click")),
                frame(":1.8", "/bank", "Sign in to My Bank 4711", [0, 0, 500, 400]),
                inside,
            ],
            active: NOTES,
            pointer: (900, 700),
            keymap: keymap(),
            ..World::default()
        })))
    }

    pub fn world(&self) -> MutexGuard<'_, World> {
        self.0.lock().unwrap_or_else(|p| p.into_inner())
    }

    pub fn display(&self) -> Box<TcpStream> {
        Box::new(x::serve(self.clone()))
    }

    pub fn x(&self) -> Result<X, String> {
        X::connect(self.display(), Some((b"MIT-MAGIC-COOKIE-1".to_vec(), COOKIE.to_vec())), 0)
    }

    pub fn access(&self) -> Access {
        // The same way as on Linux: ask the session bus where the accessibility bus is, then go there.
        let mut session = Bus::connect(Box::new(bus::serve(self.clone())), 1000).unwrap();
        let address = access::address(&mut session).unwrap();
        assert_eq!(places(&address), [Place::File(b"/run/user/1000/at-spi/bus_0".to_vec())]);
        Access::new(Bus::connect(Box::new(bus::serve(self.clone())), 1000).unwrap())
    }

    /// Everything joined as on Linux, without the bus or display being real.
    pub fn desktop(&self) -> Mine<Pc<SimSystem>> {
        let watch = Watch::default();
        self.x().unwrap().listen(watch.clone()).unwrap();
        let pc = Pc::new(self.x().unwrap(), self.access(), SimSystem(self.clone()), watch.clone());
        let mut d = app::desktop(pc, watch, None).unwrap();
        d.inner.settle = std::time::Duration::from_millis(5);
        d.quiet = std::time::Duration::from_millis(100);
        d.inner.takeover = true;
        d
    }

    /// The user presses a key or button themself.
    pub fn user(&self, what: User) {
        let mut w = self.world();
        x::user_does(&mut w, what);
    }

    pub fn finish(&self) {
        let w = self.world();
        assert!(w.wrong.is_empty(), "a real server would have refused: {:#?}", w.wrong);
        assert!(w.down.is_empty() && !w.button_down, "something is still held down: {:?}", w.down);
    }
}

pub struct SimSystem(pub Sim);

impl System for SimSystem {
    fn owner(&mut self, pid: u32) -> Option<Owner> {
        [NOTES_PID, BANK_PID, TERMINAL_PID].contains(&pid).then_some(Owner { pid, start: 7 })
    }
    fn names(&mut self, pid: u32, class: &[u8]) -> Vec<String> {
        let exe = match pid {
            NOTES_PID => "/usr/bin/shopping",
            BANK_PID => "/usr/lib/firefox/firefox",
            _ => "/usr/bin/xterm",
        };
        viola_agent::linux::proc::names(exe, "", exe.as_bytes(), class)
    }
    fn start(&mut self, args: &[String]) -> Result<(), String> {
        self.0.world().started.push(args.join(" "));
        Ok(())
    }
    fn open(&mut self, what: &str) -> Result<(), String> {
        self.start(&["open".into(), what.into()])
    }
}
