//! `viola doctor`: checks the things the agent needs, without sending anything off the machine.
//!
//! - UI Automation: can we read the desktop's UI tree? (required)
//! - Ollama: is a local model server answering on 127.0.0.1:11434? (optional: cloud models work without it)

use std::fmt;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;

/// Result of one check.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Check {
    pub name: &'static str,
    pub required: bool,
    pub ok: bool,
    pub detail: String,
}

/// All checks, in the order they ran.
#[derive(Debug, Clone, Default)]
pub struct Report {
    pub checks: Vec<Check>,
}

impl Report {
    /// True when every required check passed.
    pub fn all_required_ok(&self) -> bool {
        self.checks.iter().all(|c| c.ok || !c.required)
    }
}

impl fmt::Display for Report {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        writeln!(f, "viola {} doctor", env!("CARGO_PKG_VERSION"))?;
        for c in &self.checks {
            let mark = match (c.ok, c.required) {
                (true, _) => "ok  ",
                (false, true) => "FAIL",
                (false, false) => "skip",
            };
            writeln!(f, "  [{mark}] {:<14} {}", c.name, c.detail)?;
        }
        let verdict = if self.all_required_ok() {
            "ready"
        } else {
            "not ready"
        };
        writeln!(f, "  => {verdict}")
    }
}

/// Run every check.
pub fn run() -> Report {
    #[cfg(windows)]
    let mut checks = vec![uia_check()];
    #[cfg(not(windows))]
    let mut checks = crate::linux::check::run();
    checks.push(ollama_check(OLLAMA_ADDR));
    Report { checks }
}

const OLLAMA_ADDR: &str = "127.0.0.1:11434";

#[cfg(windows)]
fn uia_check() -> Check {
    use uiautomation::UIAutomation;

    let result = (|| -> Result<String, uiautomation::Error> {
        let automation = UIAutomation::new()?;
        let root = automation.get_root_element()?;
        let walker = automation.get_control_view_walker()?;
        let mut windows = 0usize;
        let mut next = walker.get_first_child(&root).ok();
        while let Some(el) = next {
            windows += 1;
            next = walker.get_next_sibling(&el).ok();
        }
        let root_name = root.get_name().unwrap_or_default();
        Ok(format!(
            "root '{root_name}', {windows} top-level windows visible"
        ))
    })();

    match result {
        Ok(detail) => Check {
            name: "ui-automation",
            required: true,
            ok: true,
            detail,
        },
        Err(e) => Check {
            name: "ui-automation",
            required: true,
            ok: false,
            detail: format!("cannot read the UI tree: {e}"),
        },
    }
}

/// Ask a local Ollama server for its version over plain HTTP (no extra crates, nothing leaves the machine).
pub fn ollama_check(addr: &str) -> Check {
    let fail = |detail: String| Check {
        name: "ollama",
        required: false,
        ok: false,
        detail,
    };
    let Ok(sock) = addr.parse::<SocketAddr>() else {
        return fail(format!("bad address {addr}"));
    };
    let mut stream = match TcpStream::connect_timeout(&sock, Duration::from_millis(800)) {
        Ok(s) => s,
        Err(_) => {
            return fail(format!(
                "not running on {addr} (optional; install from ollama.com for offline models)"
            ))
        }
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let req = format!("GET /api/version HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n\r\n");
    if stream.write_all(req.as_bytes()).is_err() {
        return fail("connected but could not send a request".into());
    }
    let mut body = String::new();
    let _ = stream.read_to_string(&mut body);
    match parse_version(&body) {
        Some(v) => Check {
            name: "ollama",
            required: false,
            ok: true,
            detail: format!("version {v} on {addr}"),
        },
        None => fail(format!("something answered on {addr}, but not Ollama")),
    }
}

/// Pull `"version":"x.y.z"` out of an HTTP response without a JSON crate.
fn parse_version(http: &str) -> Option<String> {
    if !http.starts_with("HTTP/1.") || !http.contains(" 200 ") {
        return None;
    }
    let key = "\"version\"";
    let after = &http[http.find(key)? + key.len()..];
    let after = after.trim_start().strip_prefix(':')?.trim_start();
    let after = after.strip_prefix('"')?;
    let end = after.find('"')?;
    Some(after[..end].to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ollama_version() {
        let resp =
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"version\": \"0.13.5\"}";
        assert_eq!(parse_version(resp).as_deref(), Some("0.13.5"));
    }

    #[test]
    fn rejects_non_200_and_missing_key() {
        assert_eq!(
            parse_version("HTTP/1.1 404 Not Found\r\n\r\n{\"version\":\"1\"}"),
            None
        );
        assert_eq!(parse_version("HTTP/1.1 200 OK\r\n\r\n{}"), None);
        assert_eq!(parse_version("garbage"), None);
    }

    #[test]
    fn closed_port_is_optional_skip() {
        // Port 9 (discard) is almost never open on a dev machine.
        let c = ollama_check("127.0.0.1:9");
        assert!(!c.ok && !c.required);
    }

    #[test]
    fn report_ready_ignores_optional_failures() {
        let r = Report {
            checks: vec![
                Check {
                    name: "a",
                    required: true,
                    ok: true,
                    detail: String::new(),
                },
                Check {
                    name: "b",
                    required: false,
                    ok: false,
                    detail: String::new(),
                },
            ],
        };
        assert!(r.all_required_ok());
    }
}
