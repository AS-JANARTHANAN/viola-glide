//! The made-up display server. It is written from the protocol description, on its own: it shares no code with the
//! client it tests.

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicU16, Ordering::SeqCst};
use std::sync::{Arc, Mutex};

use super::{Sim, User, World, COOKIE, TEST_KEYBOARD, TEST_POINTER, USER_DEVICE};

pub const ROOT: u32 = 0x1e7;
const VISUAL: u32 = 0x21;
const XTEST: u8 = 132;
const XRES: u8 = 130;
const XINPUT: u8 = 131;
const PER: usize = 7;

pub struct Client {
    out: Mutex<TcpStream>,
    seq: AtomicU16,
    /// Has asked for the raw events of all master devices.
    listens: AtomicBool,
}

fn u16_(b: &[u8], i: usize) -> u16 {
    u16::from_le_bytes([b[i], b[i + 1]])
}
fn u32_(b: &[u8], i: usize) -> u32 {
    u32::from_le_bytes([b[i], b[i + 1], b[i + 2], b[i + 3]])
}
fn put16(b: &mut [u8], i: usize, v: i32) {
    b[i..i + 2].copy_from_slice(&(v as u16).to_le_bytes());
}
fn put32(b: &mut [u8], i: usize, v: u32) {
    b[i..i + 4].copy_from_slice(&v.to_le_bytes());
}

impl Client {
    fn send(&self, mut m: Vec<u8>) {
        put16(&mut m, 2, self.seq.load(SeqCst) as i32);
        let mut out = self.out.lock().unwrap();
        // In two pieces, as it may happen on a busy computer.
        let (a, b) = m.split_at(m.len().min(17));
        let _ = out.write_all(a).and_then(|_| out.flush()).and_then(|_| out.write_all(b));
    }
}

/// A raw XInput event: type 35, extension, its kind, and the device it came from.
fn raw(w: &World, kind: u16, detail: u8, source: u16) {
    let mut m = vec![0u8; 32 + 16];
    m[0] = 35;
    m[1] = XINPUT;
    put32(&mut m, 4, 4);
    put16(&mut m, 8, kind as i32);
    put16(&mut m, 10, 2);
    put32(&mut m, 16, detail as u32);
    put16(&mut m, 20, source as i32);
    for c in w.clients.iter().filter(|c| c.listens.load(SeqCst)) {
        c.send(m.clone());
    }
}

pub fn user_does(w: &mut World, what: User) {
    match what {
        User::Clicks => raw(w, 15, 1, USER_DEVICE),
        User::EscTwice => {
            raw(w, 13, 9, USER_DEVICE);
            raw(w, 13, 9, USER_DEVICE);
        }
    }
}

/// A server for one connection.
pub fn serve(sim: Sim) -> TcpStream {
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    let client = TcpStream::connect(l.local_addr().unwrap()).unwrap();
    let (stream, _) = l.accept().unwrap();
    client.set_nodelay(true).unwrap();
    stream.set_nodelay(true).unwrap();
    std::thread::spawn(move || {
        let _ = session(sim, stream);
    });
    client
}

fn session(sim: Sim, mut s: TcpStream) -> std::io::Result<()> {
    let mut head = [0u8; 12];
    s.read_exact(&mut head)?;
    let (n, d) = (u16_(&head, 6) as usize, u16_(&head, 8) as usize);
    let mut auth = vec![0u8; n.next_multiple_of(4) + d.next_multiple_of(4)];
    s.read_exact(&mut auth)?;
    if head[0] != b'l' || u16_(&head, 2) != 11 {
        sim.world().wrong("setup");
    }
    if &auth[..n] != b"MIT-MAGIC-COOKIE-1" || &auth[n.next_multiple_of(4)..][..d] != COOKIE {
        let why = b"Authorization required, but no authorization protocol specified\n";
        let mut m = vec![0, why.len() as u8, 11, 0, 0, 0, why.len().div_ceil(4) as u8, 0];
        m.extend(why);
        m.resize(8 + why.len().next_multiple_of(4), 0);
        return s.write_all(&m);
    }
    s.write_all(&setup())?;
    let me = Arc::new(Client {
        out: Mutex::new(s.try_clone()?),
        seq: AtomicU16::new(0),
        listens: AtomicBool::new(false),
    });
    sim.world().clients.push(me.clone());
    let mut touch_ready = false;
    loop {
        let mut h = [0u8; 4];
        s.read_exact(&mut h)?;
        let len = u16_(&h, 2) as usize;
        let mut b = vec![0u8; (len * 4).saturating_sub(4)];
        s.read_exact(&mut b)?;
        me.seq.fetch_add(1, SeqCst);
        // Offsets in the description count from the start of the request.
        let r = [h.to_vec(), b].concat();
        let mut w = sim.world();
        let r = answer(&mut w, &me, &r, &mut touch_ready);
        match r {
            Ok(Some(m)) => me.send(m),
            Ok(None) => {}
            Err((code, what)) => {
                w.wrong(what);
                let mut m = vec![0u8; 32];
                m[1] = code;
                m[10] = h[0];
                me.send(m);
            }
        }
    }
}

fn setup() -> Vec<u8> {
    let mut b = vec![0u8; 32];
    put32(&mut b, 0, 12101011);
    put32(&mut b, 4, 0x0060_0000);
    put32(&mut b, 8, 0x001f_ffff);
    put16(&mut b, 16, 7); // the vendor's name, not a multiple of four
    put16(&mut b, 18, 0xffff);
    b[20] = 1; // screens
    b[21] = 2; // formats
    (b[24], b[25], b[26], b[27]) = (32, 32, 8, 255);
    b.extend(b"made up\0");
    b.extend([1, 1, 32, 0, 0, 0, 0, 0]);
    b.extend([24, 32, 32, 0, 0, 0, 0, 0]);
    let mut screen = vec![0u8; 40];
    put32(&mut screen, 0, ROOT);
    put16(&mut screen, 20, 1000);
    put16(&mut screen, 22, 800);
    put32(&mut screen, 32, VISUAL);
    screen[38] = 24;
    screen[39] = 2; // depths
    b.extend(screen);
    b.extend([1, 0, 0, 0, 0, 0, 0, 0]);
    b.extend([24, 0, 2, 0, 0, 0, 0, 0]);
    for id in [VISUAL + 1, VISUAL] {
        let mut v = vec![0u8; 24];
        put32(&mut v, 0, id);
        if id == VISUAL {
            (v[4], v[5]) = (4, 8);
            put32(&mut v, 8, 0x00ff_0000);
            put32(&mut v, 12, 0x0000_ff00);
            put32(&mut v, 16, 0x0000_00ff);
        }
        b.extend(v);
    }
    let mut m = vec![1, 0, 11, 0, 0, 0, 0, 0];
    put16(&mut m, 6, (b.len() / 4) as i32);
    m.extend(b);
    m
}

type Reply = Result<Option<Vec<u8>>, (u8, String)>;

fn atom(w: &mut World, name: &str) -> u32 {
    const FIRST: u32 = 200;
    let at = w.atoms.iter().position(|a| a == name).unwrap_or_else(|| {
        w.atoms.push(name.into());
        w.atoms.len() - 1
    });
    FIRST + at as u32
}

/// One of the windows: which one, and whether its frame is meant.
fn find(w: &World, id: u32) -> Result<(usize, bool), (u8, String)> {
    const BAD_WINDOW: u8 = 3;
    let i = w.windows.iter().position(|x| x.id == id || x.frame == id);
    let i = i.ok_or((BAD_WINDOW, format!("no window {id:#x}")))?;
    Ok((i, w.windows[i].id != id))
}

fn answer(w: &mut World, me: &Client, r: &[u8], xi_ready: &mut bool) -> Reply {
    const BAD_REQUEST: u8 = 1;
    const BAD_LENGTH: u8 = 16;
    let op = r[0];
    let size = |want: usize| {
        if r.len() == want {
            Ok(())
        } else {
            Err((BAD_LENGTH, format!("request {op}.{} has {} bytes instead of {want}", r[1], r.len())))
        }
    };
    let mut m = vec![0u8; 32];
    m[0] = 1;
    let more = |mut m: Vec<u8>, data: &[u8]| {
        m.extend(data);
        m.resize(m.len().next_multiple_of(4), 0);
        let extra = (m.len() - 32) as u32 / 4;
        put32(&mut m, 4, extra);
        Ok(Some(m))
    };
    match op {
        3 => {
            size(8)?;
            let (i, _) = find(w, u32_(r, 4))?;
            m[26] = if w.windows[i].mapped { 2 } else { 0 };
            m[27] = (w.windows[i].frame == w.windows[i].id) as u8;
            more(m, &[0; 12])
        }
        14 => {
            size(8)?;
            let (i, frame) = find(w, u32_(r, 4))?;
            let rect = if frame { w.windows[i].outer() } else { w.windows[i].rect };
            m[1] = 24;
            put32(&mut m, 8, ROOT);
            put16(&mut m, 16, rect[2]);
            put16(&mut m, 18, rect[3]);
            Ok(Some(m))
        }
        15 => {
            size(8)?;
            let id = u32_(r, 4);
            let (parent, inside) = if id == ROOT {
                (0, w.windows.iter().map(|x| x.frame).collect())
            } else {
                let (i, frame) = find(w, id)?;
                let x = &w.windows[i];
                if frame {
                    (ROOT, vec![x.id])
                } else {
                    (if x.frame == x.id { ROOT } else { x.frame }, vec![])
                }
            };
            put32(&mut m, 8, ROOT);
            put32(&mut m, 12, parent);
            put16(&mut m, 16, inside.len() as i32);
            more(m, &inside.iter().flat_map(|i: &u32| i.to_le_bytes()).collect::<Vec<_>>())
        }
        16 => {
            let n = u16_(r, 4) as usize;
            size(8 + n.next_multiple_of(4))?;
            let name = String::from_utf8_lossy(&r[8..8 + n]).into_owned();
            let a = atom(w, &name);
            put32(&mut m, 8, a);
            Ok(Some(m))
        }
        20 => {
            size(24)?;
            property(w, m, u32_(r, 4), u32_(r, 8)).and_then(|(m, data)| more(m, &data))
        }
        25 => {
            size(44)?;
            for_window_manager(w, r)
        }
        38 => {
            size(8)?;
            let (x, y) = w.pointer;
            m[1] = 1;
            put32(&mut m, 8, ROOT);
            put32(&mut m, 12, w.window_at(x, y).map_or(0, |x| x.frame));
            for (at, v) in [(16, x), (18, y), (20, x), (22, y)] {
                put16(&mut m, at, v);
            }
            // Num Lock (2nd modifier) is on, as it often is.
            let held = |code: u8, bit: i32| if w.down.contains(&code) { bit } else { 0 };
            put16(&mut m, 24, 16 | held(50, 1) | held(37, 4) | held(64, 8) | (w.caps as i32) << 1);
            Ok(Some(m))
        }
        40 => {
            size(16)?;
            let (i, frame) = find(w, u32_(r, 4))?;
            if u32_(r, 8) != ROOT {
                return Err((3, "translated into another window".into()));
            }
            let rect = if frame { w.windows[i].outer() } else { w.windows[i].rect };
            m[1] = 1;
            put16(&mut m, 12, rect[0]);
            put16(&mut m, 14, rect[1]);
            Ok(Some(m))
        }
        43 => {
            size(4)?;
            put32(&mut m, 8, w.active);
            Ok(Some(m))
        }
        73 => {
            size(20)?;
            let (x, y, wide, high) = (u16_(r, 8) as i16 as i32, u16_(r, 10) as i16 as i32, u16_(r, 12) as i32, u16_(r, 14) as i32);
            if r[1] != 2 || u32_(r, 4) != ROOT || x < 0 || y < 0 || x + wide > 1000 || y + high > 800 {
                return Err((8, "a picture beyond the screen".into()));
            }
            m[1] = 24;
            put32(&mut m, 8, VISUAL);
            // Every window has its own colour: its number, lowest byte in blue.
            let mut data = Vec::new();
            for py in y..y + high {
                for px in x..x + wide {
                    data.extend((w.window_at(px, py).map_or(0x00ff_ffff, |v| v.id >> 16)).to_le_bytes());
                }
            }
            more(m, &data)
        }
        98 => {
            let n = u16_(r, 4) as usize;
            size(8 + n.next_multiple_of(4))?;
            let name = String::from_utf8_lossy(&r[8..8 + n]).into_owned();
            let major = match name.as_str() {
                "XTEST" => XTEST,
                "X-Resource" => XRES,
                "XInputExtension" => XINPUT,
                _ => 0,
            };
            if major != 0 && !w.without.contains(&name.as_str()) {
                (m[8], m[9]) = (1, major);
            }
            Ok(Some(m))
        }
        100 => {
            let (count, first, per) = (r[1] as usize, r[4] as usize, r[5] as usize);
            size(8 + count * per * 4)?;
            if first < 8 || first + count > 256 {
                return Err((2, format!("keys {first} and {count} more don't exist")));
            }
            for k in 0..count {
                let at = 8 + k * per * 4;
                w.keymap[first - 8 + k] = [u32_(r, at), if per > 1 { u32_(r, at + 4) } else { 0 }];
            }
            // Every program is told, this one too.
            let mut e = vec![0u8; 32];
            (e[0], e[4], e[5], e[6]) = (34, 1, first as u8, count as u8);
            for c in &w.clients {
                c.send(e.clone());
            }
            Ok(None)
        }
        101 => {
            size(8)?;
            let (first, count) = (r[4] as usize, r[5] as usize);
            if first < 8 || first + count > 256 {
                return Err((2, format!("keys {first} and {count} more don't exist")));
            }
            m[1] = PER as u8;
            let mut data = Vec::new();
            for k in &w.keymap[first - 8..first - 8 + count] {
                for i in 0..PER {
                    data.extend(k.get(i).copied().unwrap_or(0).to_le_bytes());
                }
            }
            more(m, &data)
        }
        XTEST if r[1] == 2 => {
            size(36)?;
            fake_input(w, r)?;
            Ok(None)
        }
        XRES if r[1] == 0 => {
            size(8)?;
            put16(&mut m, 8, 1);
            put16(&mut m, 10, 2);
            Ok(Some(m))
        }
        XRES if r[1] == 4 => {
            size(16)?;
            if u32_(r, 4) != 1 || u32_(r, 12) != 2 {
                return Err((2, "asked for something else than one process".into()));
            }
            let (i, frame) = find(w, u32_(r, 8))?;
            // The frame belongs to the window manager.
            let pid = if frame { 99 } else { w.windows[i].pid };
            put32(&mut m, 8, 1);
            let ids: Vec<u8> = [u32_(r, 8) & 0xffe0_0000, 2, 4, pid].iter().flat_map(|v| v.to_le_bytes()).collect();
            more(m, &ids)
        }
        XINPUT if r[1] == 47 => {
            size(8)?;
            *xi_ready = (u16_(r, 4), u16_(r, 6)) >= (2, 2);
            put16(&mut m, 8, 2);
            put16(&mut m, 10, 2);
            Ok(Some(m))
        }
        XINPUT if r[1] == 48 && *xi_ready => {
            size(8)?;
            let mut data = Vec::new();
            let all = [
                (2u16, 1u16, "Virtual core pointer"),
                (3, 2, "Virtual core keyboard"),
                (TEST_POINTER, 3, "Virtual core XTEST pointer"),
                (TEST_KEYBOARD, 4, "Virtual core XTEST keyboard"),
                (USER_DEVICE, 4, "AT Translated Set 2 keyboard"),
            ];
            put16(&mut m, 8, all.len() as i32);
            for (id, kind, name) in all {
                for v in [id, kind, 2, 1, name.len() as u16, 1] {
                    data.extend(v.to_le_bytes());
                }
                data.extend(name.as_bytes());
                data.resize(data.len().next_multiple_of(4), 0);
                data.extend([0, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
            }
            more(m, &data)
        }
        XINPUT if r[1] == 46 && *xi_ready => {
            size(20)?;
            let mask = u32_(r, 16);
            let fine = u32_(r, 4) == ROOT && u16_(r, 8) == 1 && u16_(r, 12) == 1 && u16_(r, 14) == 1;
            if !fine || mask != 1 << 13 | 1 << 15 | 1 << 22 {
                return Err((2, format!("asked for other events: {mask:#x}")));
            }
            me.listens.store(true, SeqCst);
            Ok(None)
        }
        _ => Err((BAD_REQUEST, format!("unknown request {op}.{}", r[1]))),
    }
}

fn property(w: &mut World, mut m: Vec<u8>, id: u32, property: u32) -> Result<(Vec<u8>, Vec<u8>), (u8, String)> {
    let name = match property {
        39 => "WM_NAME".to_string(),
        67 => "WM_CLASS".to_string(),
        p => w.atoms.get((p as usize).wrapping_sub(200)).cloned().ok_or((5, format!("no name {p}")))?,
    };
    let numbers = |v: Vec<u32>| (32u8, v.iter().flat_map(|n| n.to_le_bytes()).collect::<Vec<u8>>());
    let (format, data) = if id == ROOT {
        // Menus and overlays aren't in the window manager's list.
        let managed = w.windows.iter().filter(|x| x.frame != x.id).map(|x| x.id).collect();
        match name.as_str() {
            "_NET_CLIENT_LIST_STACKING" => numbers(managed),
            "_NET_ACTIVE_WINDOW" => numbers(vec![w.active]),
            "_NET_SUPPORTED" => {
                let a = atom(w, "_NET_CLIENT_LIST");
                numbers(vec![a])
            }
            _ => (0, vec![]),
        }
    } else {
        let (i, frame) = find(w, id)?;
        let (title, class) = (w.windows[i].title.clone(), w.windows[i].class);
        match name.as_str() {
            _ if frame => (0, vec![]),
            "_NET_WM_NAME" => (8, title.into_bytes()),
            "WM_CLASS" => (8, class.as_bytes().to_vec()),
            "_NET_WM_WINDOW_TYPE" => {
                let a = atom(w, "_NET_WM_WINDOW_TYPE_NORMAL");
                numbers(vec![a])
            }
            _ => (0, vec![]),
        }
    };
    m[1] = format;
    if format > 0 {
        put32(&mut m, 8, 31);
        put32(&mut m, 16, data.len() as u32 / (format as u32 / 8));
    }
    Ok((m, data))
}

/// Requests to the window manager: a client message sent to the root for its owner.
fn for_window_manager(w: &mut World, r: &[u8]) -> Reply {
    let fine = r[1] == 0 && u32_(r, 4) == ROOT && u32_(r, 8) == 1 << 19 | 1 << 20 && r[12] == 33 && r[13] == 32;
    let what = w.atoms.get(u32_(r, 20) as usize - 200).cloned().unwrap_or_default();
    let (id, first) = (u32_(r, 16), u32_(r, 24));
    if !fine {
        return Err((2, "not a message a window manager would get".into()));
    }
    match (what.as_str(), first) {
        ("_NET_ACTIVE_WINDOW", 2) => {
            let (i, _) = find(w, id)?;
            let mut x = w.windows.remove(i);
            x.mapped = true;
            w.windows.push(x);
            w.active = id;
        }
        ("WM_CHANGE_STATE", 3) => {
            let (i, _) = find(w, id)?;
            w.windows[i].mapped = false;
            if w.active == id {
                w.active = 0;
            }
        }
        _ => return Err((2, format!("the window manager doesn't know {what} {first}"))),
    }
    Ok(None)
}

fn fake_input(w: &mut World, r: &[u8]) -> Result<(), (u8, String)> {
    let (kind, detail) = (r[4], r[5]);
    let bad = |what: String| Err((2, what));
    if u32_(r, 8) != 0 || r[35] != 0 {
        return bad("a press for later or for another device".into());
    }
    match kind {
        2 => {
            if w.down.contains(&detail) {
                return bad(format!("key {detail} was already down"));
            }
            w.down.push(detail);
            raw(w, 13, detail, TEST_KEYBOARD);
            w.key(detail);
            if w.interrupt.is_some_and(|(n, _)| w.typed >= n) {
                let (_, what) = w.interrupt.take().unwrap();
                user_does(w, what);
            }
        }
        3 => w.down.retain(|k| *k != detail),
        4 => {
            w.button_down = true;
            raw(w, 15, detail, TEST_POINTER);
            if detail == 1 {
                w.click();
            }
        }
        5 => w.button_down = false,
        6 => {
            if detail != 0 || u32_(r, 12) != ROOT {
                return bad("moved by an amount instead of to a place".into());
            }
            w.pointer = (u16_(r, 24) as i16 as i32, u16_(r, 26) as i16 as i32);
        }
        _ => return bad(format!("input of kind {kind}")),
    }
    Ok(())
}
