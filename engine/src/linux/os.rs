//! The few calls that exist only on Linux: local sockets, the user's number, and starting programs. This file is the
//! part that couldn't be compiled or run where the rest was written, so it is kept as small as possible.

use super::access::{self, Access};
use super::dbus::{self, Bus, Place};
use super::pc::{Pc, System};
use super::proc::{self, Owner};
use super::session;
use super::watch::Watch;
use super::wire::Wire;
use super::x11::{self, X};

/// The user's own keys for AI services and the like stay with Viola: apps she starts don't get them.
pub fn is_secret(variable: &str) -> bool {
    let v = variable.to_ascii_uppercase();
    v.starts_with("VIOLA_") || ["_KEY", "_TOKEN", "_SECRET", "_PASSWORD"].iter().any(|e| v.ends_with(e))
}

/// The Linux computer itself.
pub struct Computer;

impl System for Computer {
    fn owner(&mut self, pid: u32) -> Option<Owner> {
        proc::owner(pid)
    }
    fn names(&mut self, pid: u32, class: &[u8]) -> Vec<String> {
        proc::names_of(pid, class)
    }
    fn start(&mut self, args: &[String]) -> Result<(), String> {
        let (program, rest) = args.split_first().ok_or("Nothing to start.")?;
        let mut c = std::process::Command::new(program);
        c.args(rest).stdin(std::process::Stdio::null());
        c.stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null());
        for (name, _) in std::env::vars_os().filter(|(n, _)| is_secret(&n.to_string_lossy())) {
            c.env_remove(name);
        }
        // Ctrl+C in Viola's terminal must not close the app.
        #[cfg(target_os = "linux")]
        std::os::unix::process::CommandExt::process_group(&mut c, 0);
        let mut child = c.spawn().map_err(|e| format!("{program} couldn't be started: {e}"))?;
        std::thread::spawn(move || child.wait());
        Ok(())
    }
    fn open(&mut self, what: &str) -> Result<(), String> {
        self.start(&["xdg-open".to_string(), what.to_string()])
    }
}

#[cfg(target_os = "linux")]
mod sockets {
    use super::*;
    use std::os::linux::net::SocketAddrExt;
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::net::{SocketAddr, UnixListener, UnixStream};

    impl Wire for UnixStream {
        fn patience(&self, limit: Option<std::time::Duration>) -> std::io::Result<()> {
            self.set_read_timeout(limit)
        }
    }

    pub fn open(place: &Place) -> std::io::Result<Box<dyn Wire>> {
        let stream = match place {
            Place::File(path) => UnixStream::connect(std::ffi::OsStr::from_bytes(path))?,
            Place::Abstract(name) => UnixStream::connect_addr(&SocketAddr::from_abstract_name(name)?)?,
        };
        Ok(Box::new(stream))
    }

    pub fn uid() -> u32 {
        use std::os::unix::fs::MetadataExt;
        std::fs::metadata("/proc/self").map_or(u32::MAX, |m| m.uid())
    }

    /// Only one task at a time: a name only one program can hold. The system frees it when Viola ends.
    pub fn lock() -> Result<UnixListener, String> {
        let name = format!("viola-desktop-{}", uid());
        SocketAddr::from_abstract_name(name)
            .and_then(|a| UnixListener::bind_addr(&a))
            .map_err(|_| "Viola is already working on another task.".to_string())
    }
}

#[cfg(not(target_os = "linux"))]
mod sockets {
    use super::*;

    pub fn open(_: &Place) -> std::io::Result<Box<dyn Wire>> {
        Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "this part needs Linux"))
    }
    pub fn uid() -> u32 {
        u32::MAX
    }
    pub fn lock() -> Result<(), String> {
        Err("This part of Viola needs Linux.".into())
    }
}

pub use sockets::lock;

fn env(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.trim().is_empty())
}

/// Connects to the user's display server.
pub fn display() -> Result<X, String> {
    let session = session::detect(env);
    let shown = session.display()?;
    let (number, screen) = x11::display_numbers(shown).ok_or_else(|| format!("DISPLAY={shown} can't be used."))?;
    let socket = format!("/tmp/.X11-unix/X{number}").into_bytes();
    let wire = sockets::open(&Place::File(socket.clone()))
        .or_else(|_| sockets::open(&Place::Abstract(socket)))
        .map_err(|e| format!("The screen's server ({shown}) can't be reached: {e}."))?;
    let file = env("XAUTHORITY").or_else(|| env("HOME").map(|h| format!("{h}/.Xauthority")));
    let host = std::fs::read_to_string("/proc/sys/kernel/hostname").unwrap_or_default();
    let cookie = file.and_then(|f| std::fs::read(f).ok()).and_then(|b| x11::cookie(&b, host.trim(), number));
    X::connect(wire, cookie, screen)
}

fn bus(address: &str) -> Result<Bus, String> {
    let mut why = "its address can't be used".to_string();
    for place in dbus::places(address) {
        match sockets::open(&place).map_err(|e| e.to_string()).and_then(|w| Bus::connect(w, sockets::uid())) {
            Ok(b) => return Ok(b),
            Err(e) => why = e,
        }
    }
    Err(why)
}

/// Connects to the accessibility service, through the user's session bus.
pub fn accessibility() -> Result<Access, String> {
    let address = env("DBUS_SESSION_BUS_ADDRESS")
        .or_else(|| env("XDG_RUNTIME_DIR").map(|d| format!("unix:path={d}/bus")))
        .ok_or("No session bus was found. Start Viola from a terminal on the desktop.")?;
    let mut session = bus(&address).map_err(|e| format!("The session bus can't be reached: {e}."))?;
    let address = access::address(&mut session)?;
    let bus = bus(&address).map_err(|e| format!("The accessibility service can't be reached: {e}."))?;
    Ok(Access::new(bus))
}

/// The whole computer. `listen`: watch the user's keys and mouse too, which every command that acts needs.
pub fn connect(watch: &Watch, listen: bool) -> Result<Pc<Computer>, String> {
    let x = display()?;
    if listen {
        display()?.listen(watch.clone())?;
    }
    Ok(Pc::new(x, accessibility()?, Computer, watch.clone()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn started_apps_dont_get_the_users_keys() {
        for v in ["GROQ_API_KEY", "OPENAI_API_KEY", "VIOLA_BASE_URL", "GITHUB_TOKEN", "my_password"] {
            assert!(is_secret(v), "{v}");
        }
        for v in ["PATH", "HOME", "DISPLAY", "XAUTHORITY", "LANG", "XDG_RUNTIME_DIR"] {
            assert!(!is_secret(v), "{v}");
        }
    }

    #[cfg(not(target_os = "linux"))]
    #[test]
    fn elsewhere_it_says_so() {
        assert!(sockets::open(&Place::File(b"/x".to_vec())).is_err());
        assert!(lock().is_err());
    }
}
