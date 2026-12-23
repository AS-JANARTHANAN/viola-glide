//! The safety rules for Linux programs, files and folders. They add to `gates` and never replace it: titles, labels,
//! payments, passwords, keys and links are judged there. What differs is how programs are called, and what would run
//! as a program when it is opened.

use crate::gates::{self, Verdict};

/// Never read or operated: terminals, code editors, system tools, and the boxes that start commands.
const OFF_LIMITS: &[&str] = &[
    // terminals
    "gnome-terminal", "gnome-terminal-server", "org.gnome.terminal", "kgx", "gnome-console", "org.gnome.console",
    "ptyxis", "ptyxis-agent", "org.gnome.ptyxis", "konsole", "org.kde.konsole", "yakuake", "xterm", "uxterm",
    "lxterm", "koi8rxterm", "urxvt", "urxvtd", "rxvt", "rxvt-unicode", "alacritty", "kitty", "wezterm", "wezterm-gui",
    "foot", "footclient", "ghostty", "com.mitchellh.ghostty", "terminator", "tilix", "guake", "tilda", "terminology",
    "xfce4-terminal", "lxterminal", "mate-terminal", "qterminal", "deepin-terminal", "cosmic-term", "st",
    "st-256color", "hyper", "tabby", "warp", "warp-terminal", "rio", "cool-retro-term", "blackbox", "blackbox-terminal",
    "contour", "termite", "sakura", "roxterm", "eterm", "aterm", "io.elementary.terminal", "x-terminal-emulator",
    "ddterm", "tmux", "screen",
    // code editors
    "code", "code-oss", "code-insiders", "codium", "vscodium", "cursor", "windsurf", "antigravity", "zed", "zeditor",
    "zed-editor", "sublime_text", "subl", "emacs", "emacsclient", "gvim", "vim", "nvim-qt", "neovide", "lapce",
    "pulsar", "atom", "idea", "idea64", "pycharm", "clion", "webstorm", "goland", "rider", "phpstorm", "rustrover",
    "rubymine", "datagrip", "android-studio", "studio", "studio64", "eclipse", "netbeans", "gnome-builder",
    "org.gnome.builder", "kdevelop", "qtcreator", "geany", "idle", "idle3", "idlelib", "spyder", "monodevelop",
    // system tools
    "gnome-system-monitor", "org.gnome.systemmonitor", "ksysguard", "plasma-systemmonitor", "xfce4-taskmanager",
    "mate-system-monitor", "lxtask", "htop", "btop", "gnome-control-center", "org.gnome.settings", "systemsettings",
    "systemsettings5", "kcmshell5", "kcmshell6", "xfce4-settings-manager", "xfce4-settings-editor",
    "mate-control-center", "cinnamon-settings", "lxqt-config", "dconf-editor", "gconf-editor", "gparted",
    "gpartedbin", "gnome-disks", "gnome-disk-utility", "partitionmanager", "synaptic", "software-properties-gtk",
    "nm-connection-editor", "firewall-config", "gufw", "bleachbit", "timeshift", "timeshift-gtk", "yast2",
    "gnome-tweaks", "gnome-extensions-app", "gdebi-gtk",
    // other computers
    "virt-manager", "virtualbox", "virtualboxvm", "gnome-boxes", "remmina", "xfreerdp", "vncviewer", "krdc",
    "gnome-connections",
    // boxes that start a command
    "krunner", "gmrun", "rofi", "dmenu", "wofi", "xfce4-appfinder", "xfrun4", "ulauncher", "albert", "gexec",
    // assistants
    "claude", "claude-desktop", "viola",
];

/// Hidden completely, title too: password managers, sign-in and permission questions, lock screens, private browsers.
const SENSITIVE: &[&str] = &[
    "keepass", "keepass2", "keepassx", "keepassxc", "org.keepassxc.keepassxc", "1password", "bitwarden",
    "com.bitwarden.desktop", "lastpass", "dashlane", "authy", "enpass", "buttercup", "pwsafe", "passwordsafe",
    "proton-pass", "protonpass", "nordpass", "keeperpassword", "keeper-password-manager", "qtpass", "secrets",
    "org.gnome.world.secrets", "authenticator", "com.belmoussaoui.authenticator", "seahorse", "org.gnome.seahorse",
    "gcr-prompter", "gcr-viewer", "gnome-keyring", "gnome-keyring-daemon", "kwalletd", "kwalletd5", "kwalletd6",
    "ksecretd", "kwalletmanager", "kwalletmanager5", "lxpolkit", "lxqt-policykit-agent", "xfce-polkit", "ssh-askpass",
    "ksshaskpass", "x11-ssh-askpass", "lxqt-openssh-askpass", "gksu", "gksudo", "kdesu", "kdesudo", "lxqt-sudo",
    "i3lock", "xscreensaver", "light-locker", "xlock", "slock", "gnome-screensaver", "mate-screensaver",
    "cinnamon-screensaver", "tor browser", "torbrowser", "torbrowser-launcher", "start-tor-browser",
    "mullvad browser", "mullvadbrowser", "mullvad-browser",
];

/// Whole families of names.
const OFF_LIMITS_STARTS: &[&str] = &["jetbrains-", "gnome-terminal-", "emacs-"];
const SENSITIVE_STARTS: &[&str] =
    &["pinentry", "polkit-", "policykit-", "keepass", "1password", "bitwarden", "xscreensaver"];

const BROWSERS: &[&str] = &[
    "chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "firefox", "firefox-bin",
    "firefox-esr", "brave", "brave-browser", "msedge", "microsoft-edge", "microsoft-edge-stable", "opera", "vivaldi",
    "vivaldi-bin", "vivaldi-stable", "librewolf", "epiphany", "epiphany-browser", "falkon",
];

const FILE_MANAGERS: &[&str] = &[
    "nautilus", "org.gnome.nautilus", "dolphin", "org.kde.dolphin", "thunar", "nemo", "pcmanfm", "pcmanfm-qt", "caja",
    "konqueror", "spacefm", "krusader", "doublecmd", "io.elementary.files", "nautilus-desktop", "nemo-desktop",
    "caja-desktop", "pcmanfm-desktop",
];

/// The desktop itself: panels, docks, menus and backgrounds. Never a place to work.
const SHELLS: &[&str] = &[
    "gnome-shell", "plasmashell", "xfce4-panel", "xfdesktop", "mate-panel", "cinnamon", "lxpanel", "lxqt-panel",
    "budgie-panel", "polybar", "tint2", "conky", "docky", "plank", "cairo-dock", "dunst", "xfce4-notifyd",
    "nemo-desktop", "caja-desktop", "nautilus-desktop", "ibus-ui-gtk3", "fcitx", "fcitx5", "openbox", "xfwm4", "mutter",
];

/// Files that start something when opened, besides `gates::NOT_OPENED`.
const RUNS: &[&str] = &[
    "desktop", "run", "appimage", "deb", "rpm", "flatpak", "flatpakref", "flatpakrepo", "snap", "bash", "zsh", "fish",
    "csh", "ksh", "pl", "rb", "php", "lua", "tcl", "elf", "so", "out", "bin", "service", "timer", "ko", "jnlp", "pyz",
    "pyc", "apk", "action", "mount",
];

/// Folders with keys and passwords in them.
const SECRET_FOLDERS: &[&str] = &[".ssh", ".gnupg", ".password-store", "keyrings", "kwalletd", ".aws", ".kube"];

/// The kernel cuts a program's short name at 15 characters, so a name of exactly that length matches a longer one.
fn same(name: &str, listed: &str) -> bool {
    name == listed || (name.len() == 15 && listed.len() > 15 && listed.starts_with(name))
}

fn any(names: &[String], list: &[&str], starts: &[&str]) -> bool {
    names.iter().any(|n| {
        let n = n.strip_suffix(".exe").unwrap_or(n);
        list.iter().any(|l| same(n, l)) || starts.iter().any(|s| n.starts_with(s))
    })
}

/// May Viola read and operate this window? Every name of the program counts, and one bad name is enough. A window
/// whose program can't be found out is refused.
pub fn verdict(names: &[String], title: &str) -> Verdict {
    let Some(first) = names.first() else {
        return Verdict::Blocked("an unknown program".into());
    };
    if any(names, SENSITIVE, SENSITIVE_STARTS) {
        return Verdict::Sensitive;
    }
    let mut blocked = any(names, OFF_LIMITS, OFF_LIMITS_STARTS);
    for n in names {
        match gates::verdict(&format!("{}.exe", n.trim_end_matches(".exe")), title) {
            Verdict::Sensitive => return Verdict::Sensitive,
            Verdict::Blocked(_) => blocked = true,
            Verdict::Allowed => {}
        }
    }
    if blocked {
        Verdict::Blocked(first.clone())
    } else {
        Verdict::Allowed
    }
}

pub fn is_browser(names: &[String]) -> bool {
    any(names, BROWSERS, &[])
}

pub fn is_shell(names: &[String]) -> bool {
    any(names, SHELLS, &[])
}

pub fn is_file_manager(names: &[String]) -> bool {
    any(names, FILE_MANAGERS, &[])
}

/// Dragging in a file manager moves files: the user does that.
pub fn check_drag(names: &[String]) -> Result<(), String> {
    if is_file_manager(names) {
        return gates::check_drag("explorer.exe");
    }
    Ok(())
}

/// A program or script in a file manager is never pressed: that would start it.
pub fn check_file_tap(names: &[String], label: &str) -> Result<(), String> {
    if is_file_manager(names) {
        check_name(label)?;
    }
    Ok(())
}

/// What is typed into a file manager must not start a program from its address bar.
pub fn check_line(names: &[String], text: &str) -> Result<(), String> {
    if is_file_manager(names) {
        gates::check_line("explorer.exe", text)?;
        if text.contains("://") {
            return Err("Refused: use open_url for links.".into());
        }
        check_name(text.trim())?;
    }
    Ok(())
}

/// By its ending: a program, a script, or something that installs.
pub fn check_name(path: &str) -> Result<(), String> {
    gates::check_path(path)?;
    let name = path.trim().rsplit('/').next().unwrap_or("").to_lowercase();
    match name.rsplit_once('.') {
        Some((stem, ext)) if !stem.is_empty() && RUNS.contains(&ext) => {
            Err("Refused: the agent never starts programs, scripts or installers.".into())
        }
        _ => Ok(()),
    }
}

/// By how the file begins: a program, a script or a launcher, whatever it is called.
pub fn check_start(first_bytes: &[u8]) -> Result<(), String> {
    let text = first_bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(first_bytes);
    let runs = [b"\x7fELF".as_slice(), b"#!", b"MZ", b"!<arch>", b"\xed\xab\xee\xdb"].iter().any(|m| text.starts_with(m))
        || String::from_utf8_lossy(text).to_lowercase().contains("[desktop entry]");
    if runs {
        return Err("Refused: this file is a program or a script, and the agent never starts those.".into());
    }
    Ok(())
}

/// Folders with keys and passwords, and the system's own pretend files, stay closed.
pub fn check_place(path: &str) -> Result<(), String> {
    let hidden = path.split('/').any(|p| SECRET_FOLDERS.contains(&p));
    let system = ["/proc", "/sys", "/dev"].iter().any(|d| path == *d || path.starts_with(&format!("{d}/")));
    if hidden || system {
        return Err("Refused: the agent doesn't open that folder.".into());
    }
    Ok(())
}

/// A folder or document that may be opened, with links followed to where they really lead.
pub fn openable(path: &str, home: &str) -> Result<std::path::PathBuf, String> {
    use std::io::Read;
    let p = path.trim();
    let p = match p.strip_prefix('~') {
        Some(rest) if rest.is_empty() || rest.starts_with('/') => format!("{home}{rest}"),
        _ => p.to_string(),
    };
    check_name(&p)?;
    let real = std::fs::canonicalize(&p).map_err(|_| format!("Not found: {p}"))?;
    let shown = real.to_str().ok_or("Refused: this name has characters that can't be read.")?;
    check_name(shown)?;
    check_place(shown)?;
    let meta = std::fs::metadata(&real).map_err(|_| format!("Not found: {p}"))?;
    if meta.is_dir() {
        return Ok(real);
    }
    if !meta.is_file() {
        return Err("Refused: only folders and documents can be opened.".into());
    }
    let mut start = [0u8; 512];
    let n = std::fs::File::open(&real)
        .and_then(|mut f| f.read(&mut start))
        .map_err(|e| format!("Can't read {p}: {e}"))?;
    check_start(&start[..n])?;
    Ok(real)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn n(names: &[&str]) -> Vec<String> {
        names.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn terminals_editors_and_tools_are_blocked_by_any_name() {
        for names in [
            &["gnome-terminal-server"][..],
            &["gnome-terminal-"],
            &["python3.12", "python3", "terminator"],
            &["something", "org.gnome.ptyxis"],
            &["xterm"],
            &["code"],
            &["java", "jetbrains-idea-ce"],
            &["gnome-control-center"],
            &["gnome-control-c"],
            &["krunner"],
            &["viola"],
            &["wine64-preloader", "cmd.exe"],
        ] {
            assert!(matches!(verdict(&n(names), "notes"), Verdict::Blocked(_)), "{names:?}");
        }
        assert!(matches!(verdict(&[], "notes"), Verdict::Blocked(_)), "unknown is refused");
    }

    #[test]
    fn private_windows_are_hidden() {
        for names in [
            &["keepassxc"][..],
            &["mono-sgen", "keepass"],
            &["pinentry-gtk-2"],
            &["polkit-gnome-au"],
            &["polkit-kde-authentication-agent-1"],
            &["firefox", "tor browser"],
            &["seahorse"],
        ] {
            assert_eq!(verdict(&n(names), "x"), Verdict::Sensitive, "{names:?}");
        }
        for title in ["Mozilla Firefox Private Browsing", "New Tab - Google Chrome (Incognito)", "Sign in", "My Bank"] {
            assert_eq!(verdict(&n(&["firefox"]), title), Verdict::Sensitive, "{title}");
        }
        assert_eq!(verdict(&n(&["xterm"]), "password"), Verdict::Sensitive, "private wins over blocked");
    }

    #[test]
    fn ordinary_programs_are_allowed() {
        for names in [&["gedit"][..], &["firefox", "navigator"], &["soffice.bin"], &["gnome-calculator"], &["vlc"]] {
            assert_eq!(verdict(&n(names), "notes.txt"), Verdict::Allowed, "{names:?}");
        }
        assert!(is_browser(&n(&["firefox"])) && !is_browser(&n(&["gedit"])));
        assert!(is_browser(&n(&["google-chrome-s", "x"])), "the short name of google-chrome-stable");
    }

    #[test]
    fn file_managers_never_start_or_move_anything() {
        let fm = n(&["nautilus"]);
        assert!(check_drag(&fm).is_err());
        assert!(check_file_tap(&fm, "setup.sh").is_err());
        assert!(check_file_tap(&fm, "App.desktop").is_err());
        assert!(check_file_tap(&fm, "letter.odt").is_ok());
        assert!(check_file_tap(&fm, "Documents").is_ok());
        assert!(check_line(&fm, "bash -c ls").is_err());
        assert!(check_line(&fm, "/home/me/tool.run").is_err());
        assert!(check_line(&fm, "sftp://host").is_err());
        assert!(check_line(&fm, "/home/me/Pictures").is_ok());
        let editor = n(&["gedit"]);
        assert!(check_drag(&editor).is_ok());
        assert!(check_file_tap(&editor, "setup.sh").is_ok(), "a tab in an editor");
    }

    #[test]
    fn programs_are_never_opened() {
        for bad in ["a.sh", "/x/b.AppImage", "c.desktop", "d.deb", "e.exe", "f.py", "g.run", "h.jar"] {
            assert!(check_name(bad).is_err(), "{bad}");
        }
        for good in ["a.pdf", "/home/me/b.tar.gz", "README", "photo.JPG", ".config", "v1.2"] {
            assert!(check_name(good).is_ok(), "{good}");
        }
        for bad in [&b"\x7fELF\x02"[..], b"#!/bin/sh", b"\xef\xbb\xbf#!/bin/sh", b"MZ\x90", b"\n[Desktop Entry]\nExec=x"] {
            assert!(check_start(bad).is_err(), "{bad:?}");
        }
        assert!(check_start(b"%PDF-1.7").is_ok());
        assert!(check_start(b"").is_ok());
    }

    #[test]
    fn places_with_keys_stay_closed() {
        for bad in ["/home/me/.ssh", "/home/me/.ssh/id", "/home/me/.local/share/keyrings/x", "/proc/1/mem", "/dev"] {
            assert!(check_place(bad).is_err(), "{bad}");
        }
        assert!(check_place("/home/me/development").is_ok());
    }

    #[test]
    fn a_harmless_name_does_not_hide_a_script() {
        let dir = std::env::temp_dir().join(format!("viola-rules-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (ok, bad) = (dir.join("letter.txt"), dir.join("holiday.jpg"));
        std::fs::write(&ok, "hello").unwrap();
        std::fs::write(&bad, "#!/bin/sh\nrm x").unwrap();
        assert!(openable(ok.to_str().unwrap(), "").is_ok());
        assert!(openable(bad.to_str().unwrap(), "").is_err());
        assert!(openable(dir.to_str().unwrap(), "").is_ok());
        assert!(openable(dir.join("missing.txt").to_str().unwrap(), "").is_err());
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
