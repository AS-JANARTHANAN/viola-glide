//! The X11 protocol, as much of it as Viola needs, spoken directly to the display server. The numbers and layouts
//! follow the official description (xcb-proto: xproto, xtest, xinput and res).

use std::collections::{HashMap, VecDeque};
use std::io;
use std::time::{Duration, Instant};

use super::input::{self, Op};
use super::keys::{self, Layout};
use super::pixels::{self, Format};
use super::watch::{is_test_device, Press, Watch};
use super::windows::Rect;
use super::wire::{Pack, Peek, Wire};

const PATIENCE: Duration = Duration::from_secs(5);
/// Larger answers than this are refused; a picture of a very large screen fits.
const MAX_ANSWER: usize = 256 << 20;

/// Atoms every server knows.
pub mod atom {
    pub const ANY: u32 = 0;
    pub const WM_NAME: u32 = 39;
    pub const WM_CLASS: u32 = 67;
}

/// XInput 2 events that come from the devices themselves, whatever window has the focus.
const RAW_KEY: u16 = 13;
const RAW_BUTTON: u16 = 15;
const RAW_TOUCH: u16 = 22;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Shape {
    pub width: i32,
    pub height: i32,
    pub visible: bool,
    /// Menus, tooltips and the like, which the window manager leaves alone.
    pub unmanaged: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Pointer {
    pub x: i32,
    pub y: i32,
    /// The top-level window under it, which is the window manager's frame, or 0.
    pub over: u32,
    /// Shift, Ctrl, Alt, Super or a mouse button is held.
    pub held: bool,
    pub caps: bool,
    pub group: usize,
}

/// A connection to the display server.
pub struct X {
    wire: Box<dyn Wire>,
    seq: u16,
    /// Events and errors that came while an answer was awaited.
    events: VecDeque<Vec<u8>>,
    errors: Vec<String>,
    atoms: HashMap<&'static str, u32>,
    pub root: u32,
    pub size: (i32, i32),
    keycodes: (u8, u8),
    depth: u8,
    formats: Vec<[u8; 3]>,
    masks: [u32; 3],
    little_images: bool,
    xtest: u8,
    res: u8,
    borrowed: Vec<(u8, usize)>,
    /// An answer was missed or cut: what follows can't be told apart any more, so nothing more is asked.
    broken: bool,
}

/// ":1.0" or "unix:1" as display and screen number.
pub fn display_numbers(display: &str) -> Option<(u32, usize)> {
    let (_, n) = display.split_once(':')?;
    let (d, s) = n.split_once('.').unwrap_or((n, "0"));
    Some((d.parse().ok()?, s.parse().ok()?))
}

/// This display's entry in an `Xauthority` file: the name of the method and its secret. `host`: this computer's name.
pub fn cookie(file: &[u8], host: &str, display: u32) -> Option<(Vec<u8>, Vec<u8>)> {
    const METHOD: &[u8] = b"MIT-MAGIC-COOKIE-1";
    const LOCAL: usize = 256;
    const ANY_HOST: usize = 65535;
    let number = |at: usize| Some(u16::from_be_bytes(file.get(at..at + 2)?.try_into().ok()?) as usize);
    let (mut at, mut other) = (0, None);
    while let Some(family) = number(at) {
        at += 2;
        let mut parts: [&[u8]; 4] = [&[]; 4];
        for p in &mut parts {
            let len = number(at)?;
            *p = file.get(at + 2..at + 2 + len)?;
            at += 2 + len;
        }
        let [address, shown, name, secret] = parts;
        if name != METHOD || !(shown.is_empty() || shown == display.to_string().as_bytes()) {
            continue;
        }
        if family == ANY_HOST || (family == LOCAL && address == host.as_bytes()) {
            return Some((name.to_vec(), secret.to_vec()));
        }
        // The computer may have been renamed since the user signed in.
        if family == LOCAL && other.is_none() {
            other = Some((name.to_vec(), secret.to_vec()));
        }
    }
    other
}

fn trouble(e: io::Error) -> String {
    format!("The screen's server doesn't answer: {e}.")
}

/// A request: its number, one small value, and the rest. The length counts groups of four bytes.
fn request(opcode: u8, small: u8, body: Pack) -> Vec<u8> {
    let body = body.align(4).0;
    let mut out = Pack::default().u8(opcode).u8(small).u16(((body.len() + 4) / 4) as u16).0;
    out.extend(body);
    out
}

impl X {
    /// Signs in to the display server.
    pub fn connect(mut wire: Box<dyn Wire>, cookie: Option<(Vec<u8>, Vec<u8>)>, screen: usize) -> Result<X, String> {
        wire.patience(Some(PATIENCE)).map_err(trouble)?;
        let (name, secret) = cookie.unwrap_or_default();
        let hello = Pack::default()
            .u8(b'l')
            .u8(0)
            .u16(11)
            .u16(0)
            .u16(name.len() as u16)
            .u16(secret.len() as u16)
            .u16(0)
            .bytes(&name)
            .align(4)
            .bytes(&secret)
            .align(4);
        wire.write_all(&hello.0).map_err(trouble)?;
        let mut head = [0u8; 8];
        wire.read_exact(&mut head).map_err(trouble)?;
        let mut body = vec![0u8; head.u16_at(6) as usize * 4];
        wire.read_exact(&mut body).map_err(trouble)?;
        if head[0] != 1 {
            let why = String::from_utf8_lossy(body.part(0, head[1] as usize)).trim().to_string();
            return Err(format!("The screen's server refused the connection: {why}"));
        }
        // Offsets below count from the start of the body, 8 bytes behind the start of the message.
        let vendor = (body.u16_at(16) as usize).next_multiple_of(4);
        let formats_at = 32 + vendor;
        let formats: Vec<[u8; 3]> =
            (0..body.u8_at(21) as usize).map(|i| [0, 1, 2].map(|k| body.u8_at(formats_at + i * 8 + k))).collect();
        let mut at = formats_at + formats.len() * 8;
        for i in 0..body.u8_at(20) as usize {
            let visual = body.u32_at(at + 32);
            let depth = body.u8_at(at + 38);
            let (mut masks, mut next) = ([0; 3], at + 40);
            for _ in 0..body.u8_at(at + 39) {
                let visuals = body.u16_at(next + 2) as usize;
                next += 8;
                for _ in 0..visuals {
                    if body.u32_at(next) == visual {
                        masks = [8, 12, 16].map(|k| body.u32_at(next + k));
                    }
                    next += 24;
                }
            }
            if i == screen {
                let mut x = X {
                    wire,
                    seq: 0,
                    events: VecDeque::new(),
                    errors: Vec::new(),
                    atoms: HashMap::new(),
                    root: body.u32_at(at),
                    size: (body.u16_at(at + 20) as i32, body.u16_at(at + 22) as i32),
                    keycodes: (body.u8_at(26), body.u8_at(27)),
                    depth,
                    formats,
                    masks,
                    little_images: body.u8_at(22) == 0,
                    xtest: 0,
                    res: 0,
                    borrowed: Vec::new(),
                    broken: false,
                };
                x.xtest = x.extension("XTEST")?.ok_or("This screen can't be used by programs (XTEST is missing).")?;
                let missing = "This screen can't say which program a window belongs to (X-Resource 1.2 is missing).";
                x.res = x.extension("X-Resource")?.ok_or(missing)?;
                let v = x.call(request(x.res, 0, Pack::default().u8(1).u8(2)))?;
                if (v.u16_at(8), v.u16_at(10)) < (1, 2) {
                    return Err(missing.into());
                }
                return Ok(x);
            }
            at = next;
        }
        Err(format!("There is no screen number {screen}."))
    }

    fn lost(&mut self, e: io::Error) -> String {
        self.broken = true;
        trouble(e)
    }

    fn write(&mut self, request: &[u8]) -> Result<u16, String> {
        if self.broken {
            return Err("The connection to the screen's server was lost.".into());
        }
        self.wire.write_all(request).map_err(|e| self.lost(e))?;
        self.seq = self.seq.wrapping_add(1);
        Ok(self.seq)
    }

    /// The next whole message: an answer, an error or an event.
    fn message(&mut self) -> Result<Vec<u8>, String> {
        let mut m = vec![0u8; 32];
        self.wire.read_exact(&mut m).map_err(|e| self.lost(e))?;
        // Answers and "generic" events may be longer than 32 bytes.
        if m[0] == 1 || m[0] & 0x7f == 35 {
            let more = m.u32_at(4) as usize * 4;
            if more > MAX_ANSWER {
                self.broken = true;
                return Err("The screen's server sent something far too long.".into());
            }
            m.resize(32 + more, 0);
            self.wire.read_exact(&mut m[32..]).map_err(|e| self.lost(e))?;
        }
        Ok(m)
    }

    /// Sends a request and waits for its answer; everything else that arrives is kept for later.
    fn call(&mut self, request: Vec<u8>) -> Result<Vec<u8>, String> {
        let seq = self.write(&request)?;
        loop {
            let m = self.message()?;
            match m[0] {
                1 if m.u16_at(2) == seq => return Ok(m),
                1 => {}
                0 => {
                    let what = format!("The screen's server refused request {} (error {}).", m.u8_at(10), m.u8_at(1));
                    if m.u16_at(2) == seq {
                        return Err(what);
                    }
                    self.errors.push(what);
                }
                _ => self.events.push_back(m),
            }
        }
    }

    /// Waits until everything sent has been done, and reports what was refused.
    pub fn sync(&mut self) -> Result<(), String> {
        self.call(request(43, 0, Pack::default()))?;
        match std::mem::take(&mut self.errors).into_iter().next() {
            Some(e) => Err(e),
            None => Ok(()),
        }
    }

    fn extension(&mut self, name: &str) -> Result<Option<u8>, String> {
        let r = self.call(request(98, 0, Pack::default().u16(name.len() as u16).u16(0).bytes(name.as_bytes())))?;
        Ok((r.u8_at(8) != 0).then(|| r.u8_at(9)))
    }

    /// The number of a name such as `_NET_ACTIVE_WINDOW`.
    pub fn atom(&mut self, name: &'static str) -> Result<u32, String> {
        if let Some(a) = self.atoms.get(name) {
            return Ok(*a);
        }
        let r = self.call(request(16, 0, Pack::default().u16(name.len() as u16).u16(0).bytes(name.as_bytes())))?;
        self.atoms.insert(name, r.u32_at(8));
        Ok(r.u32_at(8))
    }

    /// A window's property as bytes, at most 64 KB; empty when it has none.
    pub fn property(&mut self, window: u32, property: u32) -> Result<Vec<u8>, String> {
        let body = Pack::default().u32(window).u32(property).u32(atom::ANY).u32(0).u32(16384);
        let r = self.call(request(20, 0, body))?;
        let bytes = r.u32_at(16) as usize * r.u8_at(1) as usize / 8;
        Ok(r.part(32, bytes).to_vec())
    }

    pub fn numbers(&mut self, window: u32, name: &'static str) -> Vec<u32> {
        let bytes = self.atom(name).and_then(|a| self.property(window, a)).unwrap_or_default();
        bytes.chunks_exact(4).map(|c| c.u32_at(0)).collect()
    }

    /// The windows inside this one, bottom first, and the one it is in.
    pub fn tree(&mut self, window: u32) -> Result<(u32, Vec<u32>), String> {
        let r = self.call(request(15, 0, Pack::default().u32(window)))?;
        let n = r.u16_at(16) as usize;
        Ok((r.u32_at(12), r.part(32, n * 4).chunks_exact(4).map(|c| c.u32_at(0)).collect()))
    }

    pub fn shape(&mut self, window: u32) -> Result<Shape, String> {
        let a = self.call(request(3, 0, Pack::default().u32(window)))?;
        let g = self.call(request(14, 0, Pack::default().u32(window)))?;
        Ok(Shape {
            width: g.u16_at(16) as i32,
            height: g.u16_at(18) as i32,
            visible: a.u8_at(26) == 2,
            unmanaged: a.u8_at(27) != 0,
        })
    }

    /// Where a window's top left corner is on the screen.
    pub fn origin(&mut self, window: u32) -> Result<(i32, i32), String> {
        let r = self.call(request(40, 0, Pack::default().u32(window).u32(self.root).u32(0)))?;
        Ok((r.i16_at(12), r.i16_at(14)))
    }

    /// The process that made a window, as the server itself knows it. (What a window says about itself in
    /// `_NET_WM_PID` could be made up.)
    pub fn pid(&mut self, window: u32) -> Option<u32> {
        const LOCAL_PID: u32 = 2;
        let r = self.call(request(self.res, 4, Pack::default().u32(1).u32(window).u32(LOCAL_PID))).ok()?;
        let mut at = 32;
        for _ in 0..r.u32_at(8).min(64) {
            let (mask, bytes) = (r.u32_at(at + 4), r.u32_at(at + 8) as usize);
            if mask == LOCAL_PID && bytes == 4 && r.len() >= at + 16 {
                return Some(r.u32_at(at + 12)).filter(|p| *p > 0 && *p < u32::MAX);
            }
            at += 12 + bytes;
        }
        None
    }

    pub fn pointer(&mut self) -> Result<Pointer, String> {
        let r = self.call(request(38, 0, Pack::default().u32(self.root)))?;
        let mask = r.u16_at(24);
        // Shift, Ctrl, Alt (1st), Super (4th), and five mouse buttons. Caps Lock and Num Lock don't count.
        const HELD: u16 = 1 | 1 << 2 | 1 << 3 | 1 << 6 | 0b11111 << 8;
        Ok(Pointer {
            x: r.i16_at(16),
            y: r.i16_at(18),
            over: r.u32_at(12),
            held: mask & HELD != 0,
            caps: mask & 2 != 0,
            group: (mask >> 13 & 3) as usize,
        })
    }

    /// The keyboard layout, with the first group in use.
    pub fn layout(&mut self) -> Result<Layout, String> {
        let (min, max) = self.keycodes;
        let count = max.saturating_sub(min).saturating_add(1);
        let r = self.call(request(101, 0, Pack::default().u8(min).u8(count).u16(0)))?;
        let syms = r.part(32, r.len()).chunks_exact(4).map(|c| c.u32_at(0)).collect();
        Ok(Layout { min, per: r.u8_at(1).max(1) as usize, syms, group: 0 })
    }

    /// Asks the window manager for something, the way task bars do.
    pub fn ask(&mut self, window: u32, what: &'static str, data: [u32; 5]) -> Result<(), String> {
        const TO_WINDOW_MANAGER: u32 = 1 << 19 | 1 << 20;
        let kind = self.atom(what)?;
        let mut body = Pack::default().u32(self.root).u32(TO_WINDOW_MANAGER).u8(33).u8(32).u16(0).u32(window).u32(kind);
        for d in data {
            body = body.u32(d);
        }
        self.write(&request(25, 0, body))?;
        self.sync()
    }

    /// Moves the pointer as a mouse would.
    pub fn move_to(&mut self, x: i32, y: i32) -> Result<(), String> {
        self.fake(6, 0, x, y)?;
        self.sync()
    }

    fn fake(&mut self, kind: u8, detail: u8, x: i32, y: i32) -> Result<(), String> {
        let body = Pack::default().u8(kind).u8(detail).u16(0).u32(0).u32(self.root).zeros(8).i16(x).i16(y).zeros(8);
        self.write(&request(self.xtest, 2, body)).map(|_| ())
    }

    fn map_key(&mut self, code: u8, sym: u32, per: usize) -> Result<(), String> {
        let mut body = Pack::default().u8(code).u8(per as u8).u16(0);
        for _ in 0..per {
            body = body.u32(sym);
        }
        self.write(&request(100, 1, body)).map(|_| ())
    }

    fn step(&mut self, op: Op, watch: &Watch, per: usize) -> Result<(), String> {
        match op {
            Op::Key { code, down } => {
                if down {
                    watch.announce(Press::Key(code), Instant::now());
                }
                self.fake(if down { 2 } else { 3 }, code, 0, 0)
            }
            Op::Button { button, down } => {
                if down {
                    watch.announce(Press::Button(button), Instant::now());
                }
                self.fake(if down { 4 } else { 5 }, button, 0, 0)
            }
            Op::Move { x, y } => self.fake(6, 0, x, y),
            Op::Wait(ms) => {
                std::thread::sleep(Duration::from_millis(ms));
                Ok(())
            }
            Op::Borrow { code, sym } => {
                if !self.borrowed.contains(&(code, per)) {
                    self.borrowed.push((code, per));
                }
                self.map_key(code, sym, per)?;
                self.sync()
            }
        }
    }

    /// Carries out a plan. If the user does something or it fails, whatever is held down is let go at once.
    pub fn send(&mut self, ops: &[Op], watch: &Watch, per: usize) -> Result<(), String> {
        let started = Instant::now();
        for (i, op) in ops.iter().enumerate() {
            let (r, sent) = if watch.stop_requested() || watch.since(started) {
                (Err("Paused: the user pressed a key or clicked.".to_string()), i)
            } else {
                (self.step(*op, watch, per), i + 1)
            };
            if let Err(e) = r {
                for let_go in input::held(ops, sent) {
                    let _ = self.step(let_go, watch, per);
                }
                let _ = self.sync();
                return Err(e);
            }
        }
        self.sync()
    }

    /// Takes the borrowed characters off their keys again.
    pub fn give_back(&mut self) {
        let borrowed = std::mem::take(&mut self.borrowed);
        if borrowed.is_empty() {
            return;
        }
        for (code, per) in borrowed {
            let _ = self.map_key(code, 0, per);
        }
        let _ = self.sync();
    }

    /// The pixels of a part of the screen, as RGB.
    pub fn picture(&mut self, r: Rect) -> Result<Vec<u8>, String> {
        const WHOLE_PIXELS: u8 = 2;
        let body =
            Pack::default().u32(self.root).i16(r[0]).i16(r[1]).u16(r[2] as u16).u16(r[3] as u16).u32(u32::MAX);
        let m = self.call(request(73, WHOLE_PIXELS, body))?;
        let depth = m.u8_at(1);
        let [_, bits, pad] = *self
            .formats
            .iter()
            .find(|f| f[0] == depth && depth == self.depth)
            .ok_or("This screen's colours aren't supported.")?;
        let format = Format {
            bits_per_pixel: bits,
            red: self.masks[0],
            green: self.masks[1],
            blue: self.masks[2],
            little_endian: self.little_images,
        };
        let (w, h) = (r[2] as usize, r[3] as usize);
        pixels::rgb(m.part(32, m.len()), w, h, pixels::stride(w, bits, pad), format)
    }

    /// Reports every key, click, scroll and touch to `watch`, on a thread of its own with this connection. Returns
    /// once it is listening; when it can't go on, `watch` is told and everything stops.
    pub fn listen(mut self, watch: Watch) -> Result<(), String> {
        let missing = "The user's keys can't be watched on this screen, so Esc twice wouldn't work (XInput 2.2 is missing).";
        let xi = self.extension("XInputExtension")?.ok_or(missing)?;
        let v = self.call(request(xi, 47, Pack::default().u16(2).u16(2)))?;
        if (v.u16_at(8), v.u16_at(10)) < (2, 2) {
            return Err(missing.into());
        }
        const ALL: u16 = 0;
        const ALL_MASTER: u16 = 1;
        let devices = self.call(request(xi, 48, Pack::default().u16(ALL).u16(0)))?;
        let test = test_devices(&devices);
        let events = 1 << RAW_KEY | 1 << RAW_BUTTON | 1 << RAW_TOUCH;
        self.write(&request(xi, 46, Pack::default().u32(self.root).u16(1).u16(0).u16(ALL_MASTER).u16(1).u32(events)))?;
        self.sync()?;
        let mut escape = self.layout()?.codes(keys::ESCAPE);
        self.wire.patience(None).map_err(trouble)?;
        watch.started();
        /// Says so however the thread ends.
        struct Ends(Watch);
        impl Drop for Ends {
            fn drop(&mut self) {
                self.0.lost();
            }
        }
        let end = Ends(watch.clone());
        std::thread::Builder::new()
            .name("viola-watch".into())
            .spawn(move || {
                let end = end;
                loop {
                    let m = match self.events.pop_front() {
                        Some(m) => m,
                        None => match self.message() {
                            Ok(m) => m,
                            Err(_) => return,
                        },
                    };
                    match m[0] & 0x7f {
                        // The keyboard layout changed: Esc may be another key now.
                        34 => match self.layout() {
                            Ok(l) => escape = l.codes(keys::ESCAPE),
                            Err(_) => return,
                        },
                        35 if m.u8_at(1) == xi => {
                            let (kind, detail, source) = (m.u16_at(8), m.u32_at(16), m.u16_at(20));
                            let press = match kind {
                                RAW_KEY => Press::Key(detail as u8),
                                RAW_BUTTON => Press::Button(detail as u8),
                                RAW_TOUCH => Press::Button(1),
                                _ => continue,
                            };
                            let is_escape = kind == RAW_KEY && escape.contains(&(detail as u8));
                            end.0.saw(press, is_escape, test.contains(&source), Instant::now());
                        }
                        _ => {}
                    }
                }
            })
            .map(|_| ())
            .map_err(|e| format!("The user's keys can't be watched: {e}"))
    }
}

/// The numbers of the devices that programs press keys with, from the server's device list.
fn test_devices(m: &[u8]) -> Vec<u16> {
    let (mut at, mut out) = (32, Vec::new());
    for _ in 0..m.u16_at(8) {
        let (classes, name) = (m.u16_at(at + 6), m.u16_at(at + 8) as usize);
        if is_test_device(&String::from_utf8_lossy(m.part(at + 12, name))) {
            out.push(m.u16_at(at));
        }
        let id = at;
        at += 12 + name.next_multiple_of(4);
        for _ in 0..classes {
            at += (m.u16_at(at + 2) as usize * 4).max(4);
        }
        debug_assert!(at > id);
        if at >= m.len() {
            break;
        }
    }
    out
}

impl Drop for X {
    fn drop(&mut self) {
        self.give_back();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requests_as_the_protocol_describes_them() {
        // GetGeometry of window 0x01020304: number 14, two groups of four bytes.
        assert_eq!(request(14, 0, Pack::default().u32(0x01020304)), [14, 0, 2, 0, 4, 3, 2, 1]);
        // InternAtom "ABCDE", filled up to a multiple of four.
        let r = request(16, 0, Pack::default().u16(5).u16(0).bytes(b"ABCDE"));
        assert_eq!(r, [16, 0, 4, 0, 5, 0, 0, 0, 65, 66, 67, 68, 69, 0, 0, 0]);
        // GetInputFocus has no body.
        assert_eq!(request(43, 0, Pack::default()), [43, 0, 1, 0]);
    }

    #[test]
    fn displays() {
        assert_eq!(display_numbers(":0"), Some((0, 0)));
        assert_eq!(display_numbers("unix:12.1"), Some((12, 1)));
        assert_eq!(display_numbers(":x"), None);
        assert_eq!(display_numbers("nothing"), None);
    }

    fn entry(family: u16, address: &str, display: &str, name: &str, secret: &[u8]) -> Vec<u8> {
        let mut out = family.to_be_bytes().to_vec();
        for p in [address.as_bytes(), display.as_bytes(), name.as_bytes(), secret] {
            out.extend((p.len() as u16).to_be_bytes());
            out.extend(p);
        }
        out
    }

    #[test]
    fn the_cookie_of_this_display() {
        const M: &str = "MIT-MAGIC-COOKIE-1";
        let file = [
            entry(0, "\u{1}\u{2}\u{3}\u{4}", "0", M, b"network"),
            entry(256, "pc", "1", M, b"other display"),
            entry(256, "pc", "0", "XDM-AUTHORIZATION-1", b"other method"),
            entry(256, "old-name", "0", M, b"renamed"),
            entry(256, "pc", "0", M, b"right"),
        ]
        .concat();
        assert_eq!(cookie(&file, "pc", 0).unwrap().1, b"right");
        assert_eq!(cookie(&file, "new", 0).unwrap().1, b"renamed");
        assert_eq!(cookie(&file, "pc", 7), None);
        assert_eq!(cookie(&file[..file.len() - 3], "nobody", 1).map(|c| c.1), None, "a cut file");
        assert_eq!(cookie(&entry(65535, "", "", M, b"any"), "pc", 5).unwrap().1, b"any");
        assert_eq!(cookie(&[], "pc", 0), None);
    }

    #[test]
    fn finds_the_test_devices() {
        let device = |id: u16, name: &str, classes: &[u16]| {
            let mut p = Pack::default().u16(id).u16(4).u16(3).u16(classes.len() as u16).u16(name.len() as u16).u16(1);
            p = p.bytes(name.as_bytes()).align(4);
            for c in classes {
                p = p.u16(0).u16(*c).u16(id).zeros(*c as usize * 4 - 6);
            }
            p.0
        };
        let mut m = Pack::default().zeros(8).u16(3).zeros(22).0;
        m.extend(device(2, "Virtual core pointer", &[3, 11, 11]));
        m.extend(device(5, "Virtual core XTEST keyboard", &[2]));
        m.extend(device(9, "Laptop keyboard", &[]));
        assert_eq!(test_devices(&m), [5]);
        assert!(test_devices(&m[..40]).is_empty());
    }
}
