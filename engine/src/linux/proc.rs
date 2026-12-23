//! Who a window belongs to: the process (its number plus its start time, so a reused number never passes for the
//! same program) and every name the program goes by. Linux programs have several: the file that runs, the kernel's
//! short name (cut to 15 characters), the script a Python or Node program was started from, and the window's class.

/// A process, exactly this one.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Owner {
    pub pid: u32,
    pub start: u64,
}

/// Start time (field 22) of /proc/<pid>/stat. The name in field 2 may itself hold spaces and brackets.
pub fn start_time(stat: &str) -> Option<u64> {
    let rest = &stat[stat.rfind(')')? + 1..];
    rest.split_whitespace().nth(19)?.parse().ok()
}

/// The last part of a path, in lower case, without the " (deleted)" the kernel adds after an update.
fn file_name(path: &str) -> String {
    let path = path.trim().trim_end_matches(" (deleted)");
    path.rsplit(['/', '\\']).next().unwrap_or("").to_lowercase()
}

/// Programs that run another program's script: the script says what it really is.
fn is_interpreter(name: &str) -> bool {
    const RUNNERS: &[&str] = &[
        "python", "pypy", "node", "nodejs", "perl", "ruby", "mono", "mono-sgen", "java", "bash", "sh", "dash", "zsh",
        "fish", "gjs", "gjs-console", "electron", "wine", "wine64", "wine-preloader", "wine64-preloader", "lua",
        "php", "tclsh", "wish", "qml", "env", "bwrap",
    ];
    let bare = name.trim_end_matches(|c: char| c.is_ascii_digit() || c == '.');
    RUNNERS.contains(&name) || RUNNERS.contains(&bare)
}

/// Every name of a program, lower case, the best one first. `exe`: where /proc/<pid>/exe points ("" if unreadable);
/// `comm`: /proc/<pid>/comm; `cmdline`: /proc/<pid>/cmdline; `class`: the window's WM_CLASS (two texts).
pub fn names(exe: &str, comm: &str, cmdline: &[u8], class: &[u8]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut add = |n: String| {
        if !n.is_empty() && !out.contains(&n) {
            out.push(n);
        }
    };
    let texts = |b: &[u8]| -> Vec<String> {
        b.split(|c| *c == 0)
            .map(|s| String::from_utf8_lossy(s).trim().to_string())
            .filter(|s| !s.is_empty())
            .collect()
    };
    let args = texts(cmdline);
    let program = file_name(exe);
    let first = args.first().map(|a| file_name(a)).unwrap_or_default();
    let comm = comm.trim().to_lowercase();
    if is_interpreter(&program) || is_interpreter(&first) {
        // `python3 -m app`, `node /opt/app/main.js`, `java -jar tool.jar`: every plain argument near the start,
        // with its folder's name for the likes of "main.js".
        for a in args.iter().skip(1).filter(|a| !a.starts_with('-')).take(3) {
            let name = file_name(a);
            let bare = name.rsplit_once('.').map_or(name.clone(), |(n, ext)| {
                if ["py", "pyw", "js", "jar", "sh", "exe", "pl", "rb", "asar"].contains(&ext) {
                    n.to_string()
                } else {
                    name.clone()
                }
            });
            let folder = a.rsplit(['/', '\\']).nth(1).unwrap_or("").to_lowercase();
            add(bare);
            if ["main", "__main__", "app", "index", "cli", "start", "run"].iter().any(|m| name.starts_with(m)) {
                add(folder);
            }
        }
    }
    // Only the kernel's short name: a kernel thread, or a number from inside a sandbox that means another process.
    let known = !(program.is_empty() && first.is_empty());
    if !known {
        return Vec::new();
    }
    add(program);
    add(first);
    add(comm);
    // The class is the window's own word: it adds a name, but never stands alone.
    for c in texts(class) {
        add(c.to_lowercase());
    }
    out
}

/// The process behind `pid`, or None when it has gone (or off Linux).
pub fn owner(pid: u32) -> Option<Owner> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    Some(Owner { pid, start: start_time(&stat)? })
}

/// The names of a running process, with its window's class.
pub fn names_of(pid: u32, class: &[u8]) -> Vec<String> {
    let exe = std::fs::read_link(format!("/proc/{pid}/exe"))
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_default();
    let comm = std::fs::read_to_string(format!("/proc/{pid}/comm")).unwrap_or_default();
    let cmdline = std::fs::read(format!("/proc/{pid}/cmdline")).unwrap_or_default();
    names(&exe, &comm, &cmdline, class)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn start_time_survives_odd_names() {
        let tail = "S 1 1 1 0 -1 4194560 1 2 3 4 5 6 7 8 20 0 3 0 987654 1 2 3";
        assert_eq!(start_time(&format!("12 (plain) {tail}")), Some(987654));
        assert_eq!(start_time(&format!("12 (a) S 9 (b c) {tail}")), Some(987654));
        assert_eq!(start_time("12 (cut) S 1"), None);
        assert_eq!(start_time(""), None);
    }

    #[test]
    fn a_program_has_all_its_names() {
        let n = names(
            "/usr/libexec/gnome-terminal-server (deleted)",
            "gnome-terminal-\n",
            b"/usr/libexec/gnome-terminal-server\0",
            b"gnome-terminal-server\0Gnome-terminal\0",
        );
        assert_eq!(n, ["gnome-terminal-server", "gnome-terminal-", "gnome-terminal"]);
    }

    #[test]
    fn scripts_are_named_after_the_script() {
        let n = names("/usr/bin/python3.12", "python3", b"/usr/bin/python3\0-E\0/usr/bin/terminator\0", b"");
        assert_eq!(n[0], "terminator");
        let n = names("/usr/bin/mono-sgen", "cli", b"/usr/bin/cli\0/usr/lib/keepass2/KeePass.exe\0", b"");
        assert_eq!(n[0], "keepass");
        let n = names("/usr/lib/electron/electron", "electron", b"electron\0/opt/bitwarden/app.asar\0", b"");
        assert!(n.contains(&"bitwarden".to_string()), "{n:?}");
        let n = names("/usr/bin/firefox", "firefox", b"firefox\0https://example.com/xterm\0", b"");
        assert!(!n.contains(&"xterm".to_string()), "an ordinary program's arguments aren't its name");
    }

    #[test]
    fn a_window_class_alone_is_not_an_identity() {
        assert!(names("", "", b"", b"gedit\0Gedit\0").is_empty());
        assert!(names("", "kworker/0:1", b"", b"gedit\0Gedit\0").is_empty(), "a kernel thread has no windows");
    }
}
