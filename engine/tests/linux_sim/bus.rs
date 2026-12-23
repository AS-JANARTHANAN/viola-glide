//! The made-up buses: signing in, the bus's own calls, the registry of apps, and the shopping app's accessibility
//! objects. One server plays both the session bus and the accessibility bus.

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;

use super::{Sim, World, BANK_PID, NOTES_PID};
use viola_agent::linux::dbus::{Message, Val};
use viola_agent::linux::tree::state;

const ROOT: &str = "/org/a11y/atspi/accessible/root";
const NULL: &str = "/org/a11y/atspi/null";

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

fn line(s: &mut TcpStream) -> std::io::Result<String> {
    let mut out = Vec::new();
    while !out.ends_with(b"\r\n") {
        let mut b = [0u8];
        s.read_exact(&mut b)?;
        out.push(b[0]);
    }
    Ok(String::from_utf8_lossy(&out).trim_end().into())
}

fn session(sim: Sim, mut s: TcpStream) -> std::io::Result<()> {
    let hello = line(&mut s)?;
    // "1000" as hexadecimal text.
    if hello != "\0AUTH EXTERNAL 31303030" {
        sim.world().wrong(format!("signed in with {hello:?}"));
        return s.write_all(b"REJECTED EXTERNAL\r\n");
    }
    s.write_all(b"OK 0123456789abcdef0123456789abcdef\r\n")?;
    if line(&mut s)? != "BEGIN" {
        sim.world().wrong("no BEGIN");
    }
    let (mut inbox, mut serial, mut greeted) = (Vec::new(), 0, false);
    loop {
        while let Some((m, used)) = Message::unpack(&inbox).unwrap() {
            inbox.drain(..used);
            if m.kind != 1 || m.serial == 0 || (!greeted && m.member != "Hello") {
                sim.world().wrong(format!("not a proper call: {m:?}"));
            }
            greeted = true;
            let (r, slow) = answer(&mut sim.world(), &m);
            serial += 1;
            let reply = match r {
                Ok(body) => Message { kind: 2, serial, answers: Some(m.serial), body, ..Message::default() },
                Err(why) => Message {
                    kind: 3,
                    serial,
                    answers: Some(m.serial),
                    error: "org.freedesktop.DBus.Error.UnknownMethod".into(),
                    body: vec![Val::Str(why)],
                    ..Message::default()
                },
            };
            if slow {
                std::thread::sleep(Duration::from_millis(1700));
            }
            // A signal in between, and the answer in two pieces.
            let signal = Message {
                kind: 4,
                serial: 900_000 + serial,
                path: "/org/a11y/atspi/cache".into(),
                interface: "org.a11y.atspi.Cache".into(),
                member: "AddAccessible".into(),
                body: vec![Val::Str("noise".into())],
                ..Message::default()
            };
            let mut bytes = if serial % 5 == 0 { signal.pack() } else { vec![] };
            bytes.extend(reply.pack());
            let (a, b) = bytes.split_at(bytes.len() / 2);
            s.write_all(a)?;
            s.flush()?;
            s.write_all(b)?;
        }
        let mut chunk = [0u8; 4096];
        let n = s.read(&mut chunk)?;
        if n == 0 {
            return Ok(());
        }
        inbox.extend(&chunk[..n]);
    }
}

fn s(t: &str) -> Val {
    Val::Str(t.into())
}

fn reference(bus: &str, path: &str) -> Val {
    Val::Struct(vec![s(bus), Val::Path(path.into())])
}

fn list(items: Vec<Val>) -> Val {
    Val::List("(so)".into(), items)
}

/// The answer, and whether it comes much too late.
fn answer(w: &mut World, m: &Message) -> (Result<Vec<Val>, String>, bool) {
    let what = format!("{}.{}", m.interface, m.member);
    let r = match (m.destination.as_str(), what.as_str(), &m.body[..]) {
        ("org.freedesktop.DBus", "org.freedesktop.DBus.Hello", []) => Ok(vec![s(":1.99")]),
        ("org.freedesktop.DBus", "org.freedesktop.DBus.GetConnectionUnixProcessID", [Val::Str(bus)]) => match bus.as_str() {
            ":1.7" => Ok(vec![Val::U32(NOTES_PID)]),
            ":1.8" => Ok(vec![Val::U32(BANK_PID)]),
            _ => Err("no such name".into()),
        },
        ("org.a11y.Bus", "org.a11y.Bus.GetAddress", []) => {
            Ok(vec![s("unix:path=/run/user/1000/at-spi/bus_0,guid=0123456789abcdef")])
        }
        ("org.a11y.Bus", "org.freedesktop.DBus.Properties.Set", [Val::Str(i), Val::Str(p), Val::Any(v)])
            if i == "org.a11y.Status" && p == "IsEnabled" && v.yes() =>
        {
            Ok(vec![])
        }
        ("org.a11y.atspi.Registry", "org.a11y.atspi.Accessible.GetChildren", []) if m.path == ROOT => {
            Ok(vec![list(vec![reference(":1.7", ROOT), reference(":1.8", ROOT)])])
        }
        (bus @ (":1.7" | ":1.8"), _, _) => return object(w, bus, m, &what),
        _ => {
            w.wrong(format!("nobody answers {} {} {what} {:?}", m.destination, m.path, m.body));
            Err("unknown".into())
        }
    };
    (r, false)
}

fn object(w: &mut World, bus: &str, m: &Message, what: &str) -> (Result<Vec<Val>, String>, bool) {
    let path = m.path.clone();
    let name = match (&m.member[..], m.body.get(1)) {
        ("Get", Some(Val::Str(p))) => format!("{path} {p}"),
        _ => format!("{path} {}", m.member),
    };
    w.calls.push(name);
    let parent = if path == ROOT { "" } else { &path };
    let children: Vec<Val> =
        w.widgets.iter().filter(|c| c.bus == bus && c.parent == parent).map(|c| reference(bus, c.path)).collect();
    let short = what.trim_start_matches("org.a11y.atspi.").trim_start_matches("org.freedesktop.DBus.");
    let any = |v: Val| Ok(vec![Val::Any(Box::new(v))]);
    if path == ROOT {
        let r = match (short, &m.body[..]) {
            ("Accessible.GetChildren", []) => Ok(vec![list(children)]),
            ("Properties.Get", [_, Val::Str(p)]) if p == "ChildCount" => any(Val::I32(children.len() as i32)),
            _ => Err("not for an app".into()),
        };
        return (r, false);
    }
    let Some(i) = w.widgets.iter().position(|x| x.bus == bus && x.path == path) else {
        return (Err("no such object".into()), false);
    };
    let x = &w.widgets[i];
    let (slow, path) = (x.slow, x.path);
    let r = match (short, &m.body[..]) {
        ("Accessible.GetRole", []) => Ok(vec![Val::U32(x.role)]),
        ("Accessible.GetState", []) => {
            Ok(vec![Val::List("u".into(), vec![Val::U32(x.states as u32), Val::U32((x.states >> 32) as u32)])])
        }
        ("Accessible.GetChildren", []) => Ok(vec![list(children)]),
        ("Accessible.GetRelationSet", []) => Ok(vec![Val::List("(ua(so))".into(), vec![])]),
        ("Accessible.GetAttributes", []) => {
            Ok(vec![Val::List("{ss}".into(), vec![Val::Pair(Box::new((s("toolkit"), s("made up"))))])])
        }
        ("Component.GetExtents", [Val::U32(1)]) => Ok(vec![Val::Struct(x.rect.iter().map(|n| Val::I32(*n)).collect())]),
        ("Component.GrabFocus", []) => {
            if x.text.is_some() {
                w.focus(path);
            }
            Ok(vec![Val::Bool(w.widgets[i].states & 1 << state::FOCUSED != 0)])
        }
        ("Properties.Get", [Val::Str(of), Val::Str(p)]) => match (of.as_str(), p.as_str()) {
            ("org.a11y.atspi.Accessible", "Name") => any(s(&x.name)),
            ("org.a11y.atspi.Accessible", "Description") => any(s("")),
            ("org.a11y.atspi.Accessible", "ChildCount") => any(Val::I32(children.len() as i32)),
            ("org.a11y.atspi.Action", "NActions") if x.action.is_some() => any(Val::I32(2)),
            ("org.a11y.atspi.Text", "CharacterCount") if x.text.is_some() => {
                any(Val::I32(x.text.as_ref().unwrap().chars().count() as i32))
            }
            _ => Err("no such property here".into()),
        },
        ("Action.GetName", [Val::I32(0)]) => Ok(vec![s("show menu")]),
        ("Action.GetName", [Val::I32(1)]) => Ok(vec![s(x.action.unwrap_or(""))]),
        ("Action.DoAction", [Val::I32(1)]) if x.action.is_some() => {
            w.press(path);
            Ok(vec![Val::Bool(true)])
        }
        ("Text.GetText", [Val::I32(from), Val::I32(to)]) if x.text.is_some() => {
            let t = x.text.clone().unwrap();
            let to = if *to < 0 { usize::MAX } else { *to as usize };
            Ok(vec![s(&t.chars().take(to).skip(*from as usize).collect::<String>())])
        }
        ("EditableText.SetTextContents", [Val::Str(t)]) if x.settable => {
            w.widgets[i].text = Some(t.clone());
            Ok(vec![Val::Bool(true)])
        }
        // Things that exist, but not on this object.
        ("Action.GetName" | "Action.DoAction" | "Text.GetText" | "EditableText.SetTextContents", _) => Err("not here".into()),
        _ => {
            w.wrong(format!("{path} has no {what} {:?}", m.body));
            Err("unknown".into())
        }
    };
    (r, slow && m.member == "DoAction")
}
