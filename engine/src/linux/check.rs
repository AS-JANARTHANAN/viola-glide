//! What `viola doctor` checks on Linux.

use super::access::Access;
use super::x11::X;
use crate::doctor::Check;

fn check(name: &'static str, required: bool, r: Result<String, String>) -> Check {
    let ok = r.is_ok();
    Check { name, required, ok, detail: r.unwrap_or_else(|e| e) }
}

/// `x`: the display server; `keys`: whether the user's keys can be watched; `access`: the accessibility service.
pub fn checks(x: Result<X, String>, keys: Result<(), String>, access: Result<Access, String>, opener: bool) -> Vec<Check> {
    let mut out = Vec::new();
    let windows = x.as_ref().map_err(|_| "no screen to ask".to_string()).map(|_| ());
    let windows = match x {
        Ok(mut x) => {
            let root = x.root;
            let known = x.atom("_NET_CLIENT_LIST").is_ok_and(|a| x.numbers(root, "_NET_SUPPORTED").contains(&a));
            out.push(check("screen", true, Ok(format!("X11, {} x {}", x.size.0, x.size.1))));
            windows.and(if known {
                Ok("the window manager lists the open windows".into())
            } else {
                Err("the window manager doesn't say which windows are open".into())
            })
        }
        Err(e) => {
            out.push(check("screen", true, Err(e)));
            windows.map(|_| String::new())
        }
    };
    out.push(check("windows", true, windows));
    out.push(check("esc-twice", true, keys.map(|_| "your keys and clicks can be noticed".into())));
    let apps = access.and_then(|mut a| a.apps()).map(|a| format!("{} apps can be read", a.len()));
    out.push(check("accessibility", true, apps));
    let open = if opener { Ok("xdg-open is there".to_string()) } else { Err("xdg-open is missing (package xdg-utils)".into()) };
    out.push(check("links", false, open));
    out.push(check("note", false, Err("Linux support is experimental: watch what it does".into())));
    out
}

/// On this computer.
pub fn run() -> Vec<Check> {
    use super::os;
    let watch = super::watch::Watch::default();
    let keys = os::display().and_then(|x| x.listen(watch));
    let opener = std::env::var_os("PATH")
        .is_some_and(|p| std::env::split_paths(&p).any(|d| d.join("xdg-open").is_file()));
    checks(os::display(), keys, os::accessibility(), opener)
}
