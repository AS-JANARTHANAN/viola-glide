//! Which display server this is. Only a local X11 session is supported: on Wayland a program can't see the other
//! windows or the user's keys, so Glide couldn't hide private windows or notice Esc twice there, and it says so.

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Session {
    X11(String),
    Wayland,
    /// A display on another computer (`ssh -X`): the programs behind its windows can't be checked.
    Remote(String),
    None,
}

/// From the environment (`env` looks a variable up). Wayland wins even when `DISPLAY` is set, because that is
/// XWayland, which shows only some of the windows and keys.
pub fn detect(env: impl Fn(&str) -> Option<String>) -> Session {
    let get = |k: &str| env(k).map(|v| v.trim().to_string()).filter(|v| !v.is_empty());
    if get("WAYLAND_DISPLAY").is_some()
        || get("XDG_SESSION_TYPE").is_some_and(|t| t.eq_ignore_ascii_case("wayland"))
    {
        return Session::Wayland;
    }
    match get("DISPLAY") {
        None => Session::None,
        Some(d) if d.starts_with(':') || d.starts_with("unix:") => Session::X11(d),
        Some(d) => Session::Remote(d),
    }
}

impl Session {
    /// The display to work on, or why there is none.
    pub fn display(&self) -> Result<&str, String> {
        match self {
            Session::X11(d) => Ok(d),
            Session::Wayland => Err(
                "This is a Wayland session, which Viola doesn't support yet. Sign out, choose the session \
                 named \"Xorg\" or \"X11\" on the sign-in screen (the small gear), and start again."
                    .into(),
            ),
            Session::Remote(d) => Err(format!(
                "The display {d} is on another computer. Viola works only on this computer's own screen."
            )),
            Session::None => Err("No screen was found. Start Viola from a terminal on the desktop.".into()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn with(vars: &[(&str, &str)]) -> Session {
        detect(|k| vars.iter().find(|(n, _)| *n == k).map(|(_, v)| v.to_string()))
    }

    #[test]
    fn only_a_local_x11_session_is_used() {
        assert_eq!(with(&[("DISPLAY", ":0")]), Session::X11(":0".into()));
        assert_eq!(
            with(&[("DISPLAY", ":0"), ("XDG_SESSION_TYPE", "x11"), ("WAYLAND_DISPLAY", "")]),
            Session::X11(":0".into())
        );
        assert_eq!(with(&[("DISPLAY", ":0"), ("WAYLAND_DISPLAY", "wayland-0")]), Session::Wayland);
        assert_eq!(with(&[("DISPLAY", ":0"), ("XDG_SESSION_TYPE", "wayland")]), Session::Wayland);
        assert_eq!(with(&[("DISPLAY", "localhost:10.0")]), Session::Remote("localhost:10.0".into()));
        assert_eq!(with(&[]), Session::None);
        for s in [Session::Wayland, Session::Remote("x:1".into()), Session::None] {
            assert!(s.display().is_err());
        }
    }
}
