//! The byte stream to a local service (the display server or the accessibility bus), and small helpers to pack and
//! unpack numbers. The stream is a trait, so the same code talks to a real socket and to the simulated services in
//! the tests.

use std::io::{self, Read, Write};
use std::time::Duration;

pub trait Wire: Read + Write + Send {
    /// How long one read may wait (None: as long as it takes).
    fn patience(&self, limit: Option<Duration>) -> io::Result<()>;
}

impl Wire for std::net::TcpStream {
    fn patience(&self, limit: Option<Duration>) -> io::Result<()> {
        self.set_read_timeout(limit)
    }
}

pub fn is_timeout(e: &io::Error) -> bool {
    matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut)
}

/// Numbers out of a message. Reading past the end gives zero, so a short message can't crash anything.
pub trait Peek {
    fn u8_at(&self, i: usize) -> u8;
    fn u16_at(&self, i: usize) -> u16;
    fn u32_at(&self, i: usize) -> u32;
    fn i16_at(&self, i: usize) -> i32 {
        self.u16_at(i) as i16 as i32
    }
    fn part(&self, from: usize, len: usize) -> &[u8];
}

impl Peek for [u8] {
    fn u8_at(&self, i: usize) -> u8 {
        self.get(i).copied().unwrap_or(0)
    }
    fn u16_at(&self, i: usize) -> u16 {
        u16::from_le_bytes([self.u8_at(i), self.u8_at(i + 1)])
    }
    fn u32_at(&self, i: usize) -> u32 {
        self.u16_at(i) as u32 | (self.u16_at(i + 2) as u32) << 16
    }
    fn part(&self, from: usize, len: usize) -> &[u8] {
        let from = from.min(self.len());
        &self[from..from.saturating_add(len).min(self.len())]
    }
}

/// Builds a message.
#[derive(Default)]
pub struct Pack(pub Vec<u8>);

impl Pack {
    pub fn u8(mut self, v: u8) -> Self {
        self.0.push(v);
        self
    }
    pub fn u16(mut self, v: u16) -> Self {
        self.0.extend(v.to_le_bytes());
        self
    }
    pub fn u32(mut self, v: u32) -> Self {
        self.0.extend(v.to_le_bytes());
        self
    }
    pub fn i16(self, v: i32) -> Self {
        self.u16(v.clamp(i16::MIN as i32, i16::MAX as i32) as i16 as u16)
    }
    pub fn bytes(mut self, b: &[u8]) -> Self {
        self.0.extend(b);
        self
    }
    pub fn zeros(mut self, n: usize) -> Self {
        self.0.resize(self.0.len() + n, 0);
        self
    }
    /// Fills up to a multiple of `n` bytes.
    pub fn align(self, n: usize) -> Self {
        let missing = self.0.len().next_multiple_of(n) - self.0.len();
        self.zeros(missing)
    }
}
