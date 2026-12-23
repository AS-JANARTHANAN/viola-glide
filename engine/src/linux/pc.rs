//! The real computer: the display server, the accessibility service and the system, joined into what the desktop
//! logic works with. Which system calls start a program or name a process is behind [`System`], so everything else
//! here runs in the tests against a simulated display server and accessibility bus.

use std::collections::HashMap;
use std::time::Duration;

use super::access::Access;
use super::desktop::{Keyboard, Machine, Pressed};
use super::input::Op;
use super::pixels;
use super::proc::Owner;
use super::tree::{Info, Obj, Source};
use super::watch::Watch;
use super::windows::{Rect, Win};
use super::x11::{atom, X};

pub trait System {
    /// The process with this number, if it is running.
    fn owner(&mut self, pid: u32) -> Option<Owner>;
    /// Every name it goes by; `class` is what its window calls itself.
    fn names(&mut self, pid: u32, class: &[u8]) -> Vec<String>;
    fn start(&mut self, args: &[String]) -> Result<(), String>;
    fn open(&mut self, what: &str) -> Result<(), String>;
}

pub struct Pc<S: System> {
    pub x: X,
    pub access: Access,
    pub system: S,
    watch: Watch,
    /// Characters per key in the layout last read.
    per: usize,
}

/// Kinds of windows that aren't places to work in.
const FURNITURE: &[&str] = &[
    "_NET_WM_WINDOW_TYPE_DESKTOP",
    "_NET_WM_WINDOW_TYPE_DOCK",
    "_NET_WM_WINDOW_TYPE_TOOLBAR",
    "_NET_WM_WINDOW_TYPE_MENU",
    "_NET_WM_WINDOW_TYPE_SPLASH",
    "_NET_WM_WINDOW_TYPE_DROPDOWN_MENU",
    "_NET_WM_WINDOW_TYPE_POPUP_MENU",
    "_NET_WM_WINDOW_TYPE_TOOLTIP",
    "_NET_WM_WINDOW_TYPE_NOTIFICATION",
    "_NET_WM_WINDOW_TYPE_COMBO",
    "_NET_WM_WINDOW_TYPE_DND",
];

impl<S: System> Pc<S> {
    pub fn new(x: X, access: Access, system: S, watch: Watch) -> Self {
        Pc { x, access, system, watch, per: 1 }
    }

    /// One window with everything known about it. None when it closed meanwhile.
    fn window(&mut self, id: u32, menu: bool) -> Option<Win> {
        let shape = self.x.shape(id).ok()?;
        let (left, top) = self.x.origin(id).ok()?;
        let class = self.x.property(id, atom::WM_CLASS).unwrap_or_default();
        let new = self.x.atom("_NET_WM_NAME").ok()?;
        let mut title = self.x.property(id, new).unwrap_or_default();
        if title.is_empty() {
            title = self.x.property(id, atom::WM_NAME).unwrap_or_default();
        }
        let owner = self.x.pid(id).and_then(|p| self.system.owner(p));
        let names = owner.map(|o| self.system.names(o.pid, &class)).unwrap_or_default();
        let kinds = self.x.numbers(id, "_NET_WM_WINDOW_TYPE");
        let mut furniture = menu;
        for k in FURNITURE {
            furniture |= self.x.atom(k).is_ok_and(|a| kinds.first() == Some(&a));
        }
        let hidden = self.x.atom("_NET_WM_STATE_HIDDEN").ok();
        let minimized = !shape.visible || self.x.numbers(id, "_NET_WM_STATE").iter().any(|s| Some(*s) == hidden);
        Some(Win {
            id,
            // Without a name it can't be checked, so it counts as unknown.
            owner: owner.filter(|_| !names.is_empty()),
            names,
            title: String::from_utf8_lossy(&title).trim_end_matches('\0').into(),
            rect: [left, top, shape.width, shape.height],
            minimized,
            furniture,
        })
    }

    /// The window right below the root that `id` is in: the frame its window manager put round it.
    fn frame(&mut self, id: u32) -> Option<u32> {
        let mut at = id;
        for _ in 0..10 {
            let (parent, _) = self.x.tree(at).ok()?;
            if parent == self.x.root {
                return Some(at);
            }
            at = parent;
        }
        None
    }

    /// The app windows with their frames, bottom first.
    fn clients(&mut self) -> Vec<(u32, u32)> {
        let root = self.x.root;
        let mut ids = self.x.numbers(root, "_NET_CLIENT_LIST_STACKING");
        if ids.is_empty() {
            ids = self.x.numbers(root, "_NET_CLIENT_LIST");
        }
        ids.into_iter().filter_map(|id| Some((id, self.frame(id)?))).collect()
    }

    /// Every top-level thing on the screen, bottom first, with the app window it stands for.
    fn stack(&mut self) -> Vec<(u32, bool)> {
        let clients = self.clients();
        let frames: HashMap<u32, u32> = clients.iter().map(|(c, f)| (*f, *c)).collect();
        let top = self.x.tree(self.x.root).map(|(_, all)| all).unwrap_or_default();
        let mut out: Vec<(u32, bool)> = Vec::new();
        for t in &top {
            match frames.get(t) {
                Some(c) => out.push((*c, false)),
                // Menus and the like: they cover what is under them.
                None if self.x.shape(*t).is_ok_and(|s| s.visible && s.width > 1 && s.height > 1) => out.push((*t, true)),
                None => {}
            }
        }
        out
    }

    /// A picture of one window, with everything that covers it painted black. A private or off-limits window is
    /// never pictured. Gives the size and the pixels as RGB.
    pub fn picture(&mut self, id: u32) -> Result<(usize, usize, Vec<u8>), String> {
        let refused = "Refused: this window is private or off-limits, so no picture was taken.";
        let look = |pc: &mut Self| -> Result<(Rect, Vec<Rect>), String> {
            let all = pc.windows();
            let at = all.iter().position(|w| w.id == id && !w.minimized).ok_or("The window isn't on the screen.")?;
            if !all[at].verdict().is_allowed() {
                return Err(refused.into());
            }
            let covers = all[..at].iter().filter(|w| !w.minimized).map(|w| pc.whole(w)).collect();
            Ok((all[at].rect, covers))
        };
        let (rect, mut covers) = look(self)?;
        let area = pixels::on_screen(rect, self.x.size.0, self.x.size.1).ok_or("The window isn't on the screen.")?;
        let mut rgb = self.x.picture(area)?;
        // Something may have moved in front, or the page may have become a sign-in, while the picture was taken.
        let (after, more) = look(self)?;
        if after != rect {
            return Err("The window moved while the picture was taken; try again.".into());
        }
        covers.extend(more);
        pixels::blacken(&mut rgb, area, &covers);
        Ok((area[2] as usize, area[3] as usize, rgb))
    }

    /// The window with its frame.
    fn whole(&mut self, w: &Win) -> Rect {
        let frame = self.frame(w.id).filter(|f| *f != w.id);
        frame
            .and_then(|f| {
                let (s, (l, t)) = (self.x.shape(f).ok()?, self.x.origin(f).ok()?);
                Some([l, t, s.width, s.height])
            })
            .unwrap_or(w.rect)
    }

}

impl<S: System> Source for Pc<S> {
    fn frames(&mut self, pid: u32) -> Vec<Obj> {
        self.access.frames(pid)
    }
    fn info(&mut self, o: &Obj) -> Option<Info> {
        self.access.info(o)
    }
    fn children(&mut self, o: &Obj, max: usize) -> (Vec<Obj>, bool) {
        self.access.children(o, max)
    }
    fn labels(&mut self, o: &Obj) -> Vec<String> {
        self.access.labels(o)
    }
    fn placeholder(&mut self, o: &Obj) -> Option<String> {
        self.access.placeholder(o)
    }
    fn text(&mut self, o: &Obj, max: i32) -> Option<String> {
        self.access.text(o, max)
    }
    fn page_url(&mut self, o: &Obj) -> Option<String> {
        self.access.page_url(o)
    }
    fn late(&self) -> bool {
        self.access.late()
    }
}

impl<S: System> Machine for Pc<S> {
    fn windows(&mut self) -> Vec<Win> {
        let stack = self.stack();
        stack.into_iter().rev().filter_map(|(id, menu)| self.window(id, menu)).collect()
    }

    fn front(&mut self) -> Option<u32> {
        let root = self.x.root;
        self.x.numbers(root, "_NET_ACTIVE_WINDOW").first().copied().filter(|w| *w != 0)
    }

    fn activate(&mut self, id: u32) {
        // 2: asked for by a program that acts for the user, like a task bar.
        let _ = self.x.ask(id, "_NET_ACTIVE_WINDOW", [2, 0, 0, 0, 0]);
    }

    fn minimize(&mut self, id: u32) {
        const ICONIC: u32 = 3;
        let _ = self.x.ask(id, "WM_CHANGE_STATE", [ICONIC, 0, 0, 0, 0]);
    }

    fn maximize(&mut self, id: u32) {
        const ADD: u32 = 1;
        let wide = self.x.atom("_NET_WM_STATE_MAXIMIZED_HORZ");
        let high = self.x.atom("_NET_WM_STATE_MAXIMIZED_VERT");
        if let (Ok(wide), Ok(high)) = (wide, high) {
            let _ = self.x.ask(id, "_NET_WM_STATE", [ADD, wide, high, 2, 0]);
        }
    }

    fn show_desktop(&mut self) {
        let root = self.x.root;
        let _ = self.x.ask(root, "_NET_SHOWING_DESKTOP", [1, 0, 0, 0, 0]);
    }

    fn begin_read(&mut self) {
        self.x.give_back();
        self.access.begin();
    }

    fn press(&mut self, o: &Obj) -> Pressed {
        self.access.press(o)
    }
    fn set_text(&mut self, o: &Obj, text: &str) -> bool {
        self.access.set_text(o, text)
    }
    fn append_text(&mut self, o: &Obj, text: &str) -> bool {
        self.access.append_text(o, text)
    }
    fn focus(&mut self, o: &Obj) -> bool {
        self.access.focus(o)
    }

    fn pointer(&mut self) -> (i32, i32) {
        self.x.pointer().map_or((0, 0), |p| (p.x, p.y))
    }

    fn point(&mut self, x: i32, y: i32) -> Option<u32> {
        self.x.move_to(x, y).ok()?;
        let p = self.x.pointer().ok()?;
        // The user moved it, or it can't go there.
        if (p.x, p.y) != (x, y) || p.over == 0 {
            return None;
        }
        let clients = self.clients();
        Some(clients.iter().find(|(_, frame)| *frame == p.over).map_or(p.over, |(client, _)| *client))
    }

    fn keyboard(&mut self) -> Result<Keyboard, String> {
        self.x.give_back();
        let p = self.x.pointer()?;
        let mut layout = self.x.layout()?;
        layout.group = p.group;
        self.per = layout.per;
        Ok(Keyboard { layout, caps: p.caps, held: p.held })
    }

    fn send(&mut self, ops: &[Op]) -> Result<(), String> {
        self.x.send(ops, &self.watch, self.per)
    }

    fn start(&mut self, args: &[String]) -> Result<(), String> {
        self.system.start(args)
    }

    fn open(&mut self, what: &str) -> Result<(), String> {
        self.system.open(what)
    }

    fn sleep(&mut self, time: Duration) {
        std::thread::sleep(time);
    }
}
