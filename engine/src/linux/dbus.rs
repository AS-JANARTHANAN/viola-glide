//! D-Bus, as much of it as Viola needs: signing in, calling a method, and reading its answer. Written after the D-Bus
//! specification. Other programs decide what is in the answers, so sizes and depth are limited.

use std::time::{Duration, Instant};

use super::wire::{is_timeout, Pack, Peek, Wire};

const MAX_MESSAGE: usize = 16 << 20;
const MAX_DEPTH: usize = 8;

/// A value in a message.
#[derive(Debug, Clone, PartialEq)]
pub enum Val {
    Byte(u8),
    Bool(bool),
    I32(i32),
    U32(u32),
    /// Any other number; Viola needs none of them, but they may be part of an answer.
    Other(u64),
    Str(String),
    Path(String),
    Sig(String),
    /// A list, with the signature of what is in it.
    List(String, Vec<Val>),
    Struct(Vec<Val>),
    Pair(Box<(Val, Val)>),
    Any(Box<Val>),
}

impl Val {
    fn signature(&self) -> String {
        match self {
            Val::Byte(_) => "y".into(),
            Val::Bool(_) => "b".into(),
            Val::I32(_) => "i".into(),
            Val::U32(_) => "u".into(),
            Val::Other(_) => "t".into(),
            Val::Str(_) => "s".into(),
            Val::Path(_) => "o".into(),
            Val::Sig(_) => "g".into(),
            Val::List(of, _) => format!("a{of}"),
            Val::Struct(v) => format!("({})", v.iter().map(Val::signature).collect::<String>()),
            Val::Pair(p) => format!("{{{}{}}}", p.0.signature(), p.1.signature()),
            Val::Any(_) => "v".into(),
        }
    }

    pub fn text(&self) -> Option<&str> {
        match self {
            Val::Str(s) | Val::Path(s) => Some(s),
            Val::Any(v) => v.text(),
            _ => None,
        }
    }
    pub fn number(&self) -> Option<i64> {
        match self {
            Val::I32(n) => Some(*n as i64),
            Val::U32(n) => Some(*n as i64),
            Val::Any(v) => v.number(),
            _ => None,
        }
    }
    pub fn yes(&self) -> bool {
        matches!(self, Val::Bool(true))
    }
    pub fn items(&self) -> &[Val] {
        match self {
            Val::List(_, v) | Val::Struct(v) => v,
            _ => &[],
        }
    }
}

/// Bytes each kind of value starts at a multiple of.
fn alignment(kind: u8) -> usize {
    match kind {
        b'y' | b'g' | b'v' => 1,
        b'n' | b'q' => 2,
        b'x' | b't' | b'd' | b'(' | b'{' => 8,
        _ => 4,
    }
}

fn put(out: Pack, v: &Val) -> Pack {
    let text = |out: Pack, s: &str| out.align(4).u32(s.len() as u32).bytes(s.as_bytes()).u8(0);
    match v {
        Val::Byte(b) => out.u8(*b),
        Val::Bool(b) => out.align(4).u32(*b as u32),
        Val::I32(n) => out.align(4).u32(*n as u32),
        Val::U32(n) => out.align(4).u32(*n),
        Val::Other(n) => out.align(8).bytes(&n.to_le_bytes()),
        Val::Str(s) | Val::Path(s) => text(out, s),
        Val::Sig(s) => out.u8(s.len() as u8).bytes(s.as_bytes()).u8(0),
        Val::Struct(v) => v.iter().fold(out.align(8), put),
        Val::Pair(p) => put(put(out.align(8), &p.0), &p.1),
        Val::Any(v) => put(put(out, &Val::Sig(v.signature())), v),
        Val::List(of, v) => {
            // The length counts from the first item, after the gap that brings it into place.
            let out = out.align(4);
            let at = out.0.len();
            let out = out.u32(0).align(alignment(of.as_bytes().first().copied().unwrap_or(b'y')));
            let from = out.0.len();
            let mut out = v.iter().fold(out, put);
            let len = (out.0.len() - from) as u32;
            out.0[at..at + 4].copy_from_slice(&len.to_le_bytes());
            out
        }
    }
}

/// The first whole type of a signature, and the rest.
fn one_type(sig: &str) -> Option<(&str, &str)> {
    let b = sig.as_bytes();
    let mut i = 0;
    while b.get(i) == Some(&b'a') {
        i += 1;
    }
    let mut depth = 0;
    loop {
        match b.get(i)? {
            b'(' | b'{' => depth += 1,
            b')' | b'}' => depth -= 1,
            _ => {}
        }
        i += 1;
        if depth == 0 {
            return Some(sig.split_at(i));
        }
        if depth < 0 {
            return None;
        }
    }
}

struct Reader<'a> {
    data: &'a [u8],
    at: usize,
}

impl Reader<'_> {
    fn align(&mut self, n: usize) {
        self.at = self.at.next_multiple_of(n);
    }
    fn take(&mut self, n: usize) -> Option<&[u8]> {
        let part = self.data.get(self.at..self.at.checked_add(n)?)?;
        self.at += n;
        Some(part)
    }
    fn u32(&mut self) -> Option<u32> {
        self.align(4);
        self.take(4).map(|b| b.u32_at(0))
    }

    fn one(&mut self, sig: &str, depth: usize) -> Option<Val> {
        if depth > MAX_DEPTH {
            return None;
        }
        let kind = *sig.as_bytes().first()?;
        self.align(alignment(kind));
        Some(match kind {
            b'y' => Val::Byte(self.take(1)?[0]),
            b'b' => Val::Bool(self.u32()? != 0),
            b'i' => Val::I32(self.u32()? as i32),
            b'u' | b'h' => Val::U32(self.u32()?),
            b'n' | b'q' => Val::Other(self.take(2)?.u16_at(0) as u64),
            b'x' | b't' | b'd' => {
                let b = self.take(8)?;
                Val::Other(b.u32_at(0) as u64 | (b.u32_at(4) as u64) << 32)
            }
            b's' | b'o' => {
                let n = self.u32()? as usize;
                let s = String::from_utf8_lossy(self.take(n)?).into_owned();
                self.take(1)?;
                if kind == b's' {
                    Val::Str(s)
                } else {
                    Val::Path(s)
                }
            }
            b'g' => {
                let n = self.take(1)?[0] as usize;
                let s = String::from_utf8_lossy(self.take(n)?).into_owned();
                self.take(1)?;
                Val::Sig(s)
            }
            b'v' => {
                let Val::Sig(s) = self.one("g", depth + 1)? else { return None };
                let (first, rest) = one_type(&s)?;
                rest.is_empty().then_some(())?;
                Val::Any(Box::new(self.one(first, depth + 1)?))
            }
            b'(' => Val::Struct(self.all(sig.get(1..sig.len() - 1)?, depth + 1)?),
            b'{' => {
                let mut v = self.all(sig.get(1..sig.len() - 1)?, depth + 1)?;
                (v.len() == 2).then_some(())?;
                let second = v.pop()?;
                Val::Pair(Box::new((v.pop()?, second)))
            }
            b'a' => {
                let of = &sig[1..];
                let n = self.u32()? as usize;
                self.align(alignment(*of.as_bytes().first()?));
                let end = self.at.checked_add(n).filter(|e| *e <= self.data.len())?;
                let mut v = Vec::new();
                while self.at < end {
                    let before = self.at;
                    v.push(self.one(of, depth + 1)?);
                    (self.at > before).then_some(())?;
                }
                (self.at == end).then_some(())?;
                Val::List(of.into(), v)
            }
            _ => return None,
        })
    }

    fn all(&mut self, mut sig: &str, depth: usize) -> Option<Vec<Val>> {
        let mut out = Vec::new();
        while !sig.is_empty() {
            let (first, rest) = one_type(sig)?;
            out.push(self.one(first, depth)?);
            sig = rest;
        }
        Some(out)
    }
}

/// The values in `data`, which has this signature. None when it isn't well formed.
pub fn unpack(sig: &str, data: &[u8]) -> Option<Vec<Val>> {
    Reader { data, at: 0 }.all(sig, 0)
}

pub fn pack(values: &[Val]) -> Vec<u8> {
    values.iter().fold(Pack::default(), put).0
}

/// A whole message. The kinds are 1 a call, 2 an answer, 3 an error and 4 a signal.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Message {
    pub kind: u8,
    pub serial: u32,
    /// The call this answers.
    pub answers: Option<u32>,
    pub path: String,
    pub interface: String,
    pub member: String,
    pub destination: String,
    pub error: String,
    pub body: Vec<Val>,
}

impl Message {
    pub fn pack(&self) -> Vec<u8> {
        let mut fields = Vec::new();
        let mut add = |code: u8, v: Val| fields.push(Val::Struct(vec![Val::Byte(code), Val::Any(Box::new(v))]));
        if !self.path.is_empty() {
            add(1, Val::Path(self.path.clone()));
        }
        for (code, s) in [(2, &self.interface), (3, &self.member), (4, &self.error)] {
            if !s.is_empty() {
                add(code, Val::Str(s.clone()));
            }
        }
        if let Some(n) = self.answers {
            add(5, Val::U32(n));
        }
        if !self.destination.is_empty() {
            add(6, Val::Str(self.destination.clone()));
        }
        if !self.body.is_empty() {
            add(8, Val::Sig(self.body.iter().map(Val::signature).collect()));
        }
        let body = pack(&self.body);
        let head = Pack::default().u8(b'l').u8(self.kind).u8(0).u8(1).u32(body.len() as u32).u32(self.serial);
        put(head, &Val::List("(yv)".into(), fields)).align(8).bytes(&body).0
    }

    /// The first message in `data` and its length; Ok(None) while it isn't all there yet.
    pub fn unpack(data: &[u8]) -> Result<Option<(Message, usize)>, String> {
        let bad = || "The accessibility service sent something that can't be read.".to_string();
        if data.len() < 16 {
            return Ok(None);
        }
        if data[0] != b'l' || data[3] != 1 {
            return Err(bad());
        }
        let (body, fields) = (data.u32_at(4) as usize, data.u32_at(12) as usize);
        if body > MAX_MESSAGE || fields > MAX_MESSAGE {
            return Err(bad());
        }
        let start = (16 + fields).next_multiple_of(8);
        let end = start + body;
        if data.len() < end {
            return Ok(None);
        }
        let mut m = Message { kind: data[1], serial: data.u32_at(8), ..Message::default() };
        let mut head = Reader { data: &data[..16 + fields], at: 12 };
        let list = head.one("a(yv)", 0).ok_or_else(bad)?;
        let mut signature = String::new();
        for f in list.items() {
            let [Val::Byte(code), Val::Any(v)] = f.items() else { continue };
            let s = v.text().unwrap_or("").to_string();
            match (code, &**v) {
                (1, _) => m.path = s,
                (2, _) => m.interface = s,
                (3, _) => m.member = s,
                (4, _) => m.error = s,
                (5, Val::U32(n)) => m.answers = Some(*n),
                (6, _) => m.destination = s,
                (8, Val::Sig(g)) => signature = g.clone(),
                _ => {}
            }
        }
        m.body = unpack(&signature, &data[start..end]).ok_or_else(bad)?;
        Ok(Some((m, end)))
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Fail {
    /// No answer in time. It may still happen.
    Late,
    Refused(String),
    /// The connection is of no use any more.
    Lost(String),
}

impl std::fmt::Display for Fail {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Fail::Late => write!(f, "no answer in time"),
            Fail::Refused(e) | Fail::Lost(e) => write!(f, "{e}"),
        }
    }
}

/// Where a bus listens, from an address such as `unix:path=/run/user/1000/bus;unix:abstract=/tmp/x,guid=1`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Place {
    File(Vec<u8>),
    /// A name in the kernel's own list instead of the file system.
    Abstract(Vec<u8>),
}

pub fn places(address: &str) -> Vec<Place> {
    let plain = |s: &str| -> Option<Vec<u8>> {
        let (b, mut out, mut i) = (s.as_bytes(), Vec::new(), 0);
        while i < b.len() {
            if b[i] == b'%' {
                out.push(u8::from_str_radix(s.get(i + 1..i + 3)?, 16).ok()?);
                i += 3;
            } else {
                out.push(b[i]);
                i += 1;
            }
        }
        Some(out)
    };
    address
        .split(';')
        .filter_map(|a| a.trim().strip_prefix("unix:"))
        .filter_map(|a| {
            a.split(',').find_map(|kv| match kv.split_once('=')? {
                ("path", v) => plain(v).map(Place::File),
                ("abstract", v) => plain(v).map(Place::Abstract),
                _ => None,
            })
        })
        .collect()
}

pub struct Bus {
    wire: Box<dyn Wire>,
    serial: u32,
    /// Bytes that have arrived but aren't a whole message yet. They stay when a call runs out of time.
    inbox: Vec<u8>,
    lost: bool,
}

impl Bus {
    /// Signs in as this user, and says hello, which has to be the first call.
    pub fn connect(mut wire: Box<dyn Wire>, uid: u32) -> Result<Bus, String> {
        let io = |e: std::io::Error| format!("the bus doesn't answer: {e}");
        wire.patience(Some(Duration::from_secs(5))).map_err(io)?;
        let id: String = uid.to_string().bytes().map(|b| format!("{b:02x}")).collect();
        wire.write_all(format!("\0AUTH EXTERNAL {id}\r\n").as_bytes()).map_err(io)?;
        let mut line = Vec::new();
        while !line.ends_with(b"\r\n") {
            let mut b = [0u8; 1];
            wire.read_exact(&mut b).map_err(io)?;
            line.push(b[0]);
            if line.len() > 4096 {
                return Err("the bus sent an endless line".into());
            }
        }
        if !line.starts_with(b"OK ") {
            return Err("the bus refused this user".into());
        }
        wire.write_all(b"BEGIN\r\n").map_err(io)?;
        let mut bus = Bus { wire, serial: 0, inbox: Vec::new(), lost: false };
        let dbus = "org.freedesktop.DBus";
        bus.call(dbus, "/org/freedesktop/DBus", dbus, "Hello", vec![], Duration::from_secs(5))
            .map_err(|e| format!("the bus didn't say hello: {e}"))?;
        Ok(bus)
    }

    pub fn call(
        &mut self,
        to: &str,
        path: &str,
        interface: &str,
        member: &str,
        body: Vec<Val>,
        limit: Duration,
    ) -> Result<Vec<Val>, Fail> {
        if self.lost {
            return Err(Fail::Lost("the bus was lost".into()));
        }
        self.serial = self.serial.wrapping_add(1).max(1);
        let serial = self.serial;
        let m = Message {
            kind: 1,
            serial,
            path: path.into(),
            interface: interface.into(),
            member: member.into(),
            destination: to.into(),
            body,
            ..Message::default()
        };
        self.wire.write_all(&m.pack()).map_err(|e| self.gone(e.to_string()))?;
        let until = Instant::now() + limit;
        loop {
            // Answers to earlier calls that ran out of time, and signals, are passed over.
            while let Some((m, used)) = Message::unpack(&self.inbox).map_err(|e| self.gone(e))? {
                self.inbox.drain(..used);
                if m.answers == Some(serial) {
                    return match m.kind {
                        2 => Ok(m.body),
                        _ => Err(Fail::Refused(format!(
                            "{} {}",
                            m.error,
                            m.body.first().and_then(Val::text).unwrap_or("")
                        ))),
                    };
                }
            }
            let left = until.saturating_duration_since(Instant::now());
            if left < Duration::from_millis(1) {
                return Err(Fail::Late);
            }
            self.wire.patience(Some(left)).map_err(|e| self.gone(e.to_string()))?;
            let mut chunk = [0u8; 16384];
            match self.wire.read(&mut chunk) {
                Ok(0) => return Err(self.gone("the bus closed the connection".into())),
                Ok(n) => self.inbox.extend(&chunk[..n]),
                Err(e) if is_timeout(&e) => return Err(Fail::Late),
                Err(e) if e.kind() == std::io::ErrorKind::Interrupted => {}
                Err(e) => return Err(self.gone(e.to_string())),
            }
        }
    }

    fn gone(&mut self, why: String) -> Fail {
        self.lost = true;
        Fail::Lost(why)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(t: &str) -> Val {
        Val::Str(t.into())
    }

    #[test]
    fn values_lie_where_the_specification_says() {
        // The specification's own example: the byte array 5 has the length 1 in front.
        assert_eq!(pack(&[Val::List("y".into(), vec![Val::Byte(5)])]), [1, 0, 0, 0, 5]);
        // "The int64 5 in an array": the gap up to 8 isn't part of the length.
        let long = pack(&[Val::List("t".into(), vec![Val::Other(5)])]);
        assert_eq!(long, [8, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0, 0, 0, 0, 0, 0]);
        // Three texts one after the other: "foo", "+", "bar", each brought to a multiple of four.
        let texts = pack(&[s("foo"), s("+"), s("bar")]);
        assert_eq!(
            texts,
            [3, 0, 0, 0, b'f', b'o', b'o', 0, 1, 0, 0, 0, b'+', 0, 0, 0, 3, 0, 0, 0, b'b', b'a', b'r', 0]
        );
        assert_eq!(pack(&[Val::Any(Box::new(Val::U32(7)))]), [1, b'u', 0, 0, 7, 0, 0, 0]);
        assert_eq!(pack(&[Val::List("(ii)".into(), vec![])]), [0; 8], "even an empty list has the gap");
    }

    #[test]
    fn there_and_back() {
        let v = vec![
            Val::Byte(1),
            Val::Bool(true),
            Val::I32(-5),
            s("வணக்கம்"),
            Val::List("(so)".into(), vec![Val::Struct(vec![s(":1.2"), Val::Path("/a".into())])]),
            Val::List("{ss}".into(), vec![Val::Pair(Box::new((s("k"), s("v"))))]),
            Val::Any(Box::new(Val::List("u".into(), vec![Val::U32(3), Val::U32(4)]))),
            Val::Struct(vec![Val::I32(1), Val::I32(2), Val::I32(3), Val::I32(4)]),
        ];
        let sig: String = v.iter().map(Val::signature).collect();
        assert_eq!(sig, "ybisa(so)a{ss}v(iiii)");
        assert_eq!(unpack(&sig, &pack(&v)).unwrap(), v);
    }

    #[test]
    fn a_call_byte_by_byte() {
        let m = Message { kind: 1, serial: 1, path: "/a".into(), member: "Hi".into(), ..Message::default() };
        #[rustfmt::skip]
        let want = [
            b'l', 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0,
            27, 0, 0, 0, // the header fields: 27 bytes
            1, 1, b'o', 0, 2, 0, 0, 0, b'/', b'a', 0, 0, 0, 0, 0, 0, // the path, and up to a multiple of 8
            3, 1, b's', 0, 2, 0, 0, 0, b'H', b'i', 0, 0, 0, 0, 0, 0, // the name, and up to a multiple of 8
        ];
        assert_eq!(m.pack(), want);
        assert_eq!(Message::unpack(&want).unwrap(), Some((m, 48)));
        assert_eq!(Message::unpack(&want[..47]).unwrap(), None, "not all there yet");
    }

    #[test]
    fn nonsense_is_refused() {
        assert!(unpack("s", &[255, 255, 255, 255, 0]).is_none());
        assert!(unpack("au", &[3, 0, 0, 0, 1, 0, 0]).is_none());
        assert!(unpack("a()", &[8, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]).is_none(), "endless");
        assert!(unpack("(s", &[0; 8]).is_none());
        assert!(unpack("Z", &[0; 8]).is_none());
        let deep = [1u8, b'v', 0].repeat(50);
        assert!(unpack("v", &deep).is_none());
        let mut huge = Message { kind: 1, serial: 1, ..Message::default() }.pack();
        huge[7] = 0x7f;
        assert!(Message::unpack(&huge).is_err());
        assert!(Message::unpack(&[b'B'; 16]).is_err());
    }

    #[test]
    fn addresses() {
        assert_eq!(places("unix:path=/run/user/1000/bus"), [Place::File(b"/run/user/1000/bus".to_vec())]);
        assert_eq!(
            places("tcp:host=x;unix:abstract=/tmp/a%20b,guid=12;unix:path=/c"),
            [Place::Abstract(b"/tmp/a b".to_vec()), Place::File(b"/c".to_vec())]
        );
        assert!(places("unix:tmpdir=/tmp").is_empty() && places("").is_empty() && places("unix:path=%z").is_empty());
    }
}
