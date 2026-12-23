//! Starting apps from their `.desktop` files. Only the apps in `gates::APPS`, only through the file the system
//! installed for them, never through a shell, and never one that runs in a terminal.

use std::path::{Path, PathBuf};

use crate::gates;

/// The words of `gates::APPS` and the `.desktop` files (without the ending) that mean the same on Linux, best first.
const APPS: &[(&str, &[&str])] = &[
    (
        "chrome",
        &["google-chrome", "com.google.Chrome", "chromium", "chromium-browser", "chromium_chromium", "org.chromium.Chromium"],
    ),
    ("edge", &["microsoft-edge", "com.microsoft.Edge"]),
    ("firefox", &["firefox", "firefox_firefox", "org.mozilla.firefox", "firefox-esr"]),
    (
        "notepad",
        &[
            "org.gnome.TextEditor", "org.gnome.gedit", "gedit", "org.kde.kwrite", "org.xfce.mousepad", "mousepad",
            "xed", "org.x.editor", "pluma", "featherpad", "l3afpad", "leafpad",
        ],
    ),
    (
        "calculator",
        &["org.gnome.Calculator", "gnome-calculator", "org.kde.kcalc", "mate-calc", "galculator", "qalculate-gtk", "lxqt-calculator"],
    ),
    (
        "paint",
        &["org.kde.kolourpaint", "com.github.maoschanz.drawing", "pinta", "com.github.PintaProject.Pinta", "mtpaint"],
    ),
    (
        "explorer",
        &["org.gnome.Nautilus", "org.kde.dolphin", "thunar", "nemo", "caja", "pcmanfm", "pcmanfm-qt", "io.elementary.files"],
    ),
    ("vlc", &["vlc", "org.videolan.VLC"]),
    ("spotify", &["spotify", "spotify_spotify", "com.spotify.Client"]),
    ("word", &["libreoffice-writer", "org.libreoffice.LibreOffice.writer"]),
    ("excel", &["libreoffice-calc", "org.libreoffice.LibreOffice.calc"]),
    ("powerpoint", &["libreoffice-impress", "org.libreoffice.LibreOffice.impress"]),
];

/// The `.desktop` names for an app word, refused by the same gate as on Windows when the word isn't an allowed app.
pub fn ids(app: &str) -> Result<&'static [&'static str], String> {
    let exe = gates::app_exe(app)?;
    // "calc", "google chrome" and "files" are the same app under another word: compare by the gate's own program.
    APPS.iter()
        .find(|(word, _)| gates::app_exe(word).as_deref() == Ok(exe))
        .map(|(_, ids)| *ids)
        .ok_or_else(|| format!("Refused: {app} isn't known on Linux."))
}

/// What to look for in window names and titles when the user says `app`.
pub fn words(app: &str) -> Vec<String> {
    let app = app.trim().to_lowercase();
    let app = app.trim_end_matches(".exe").to_string();
    let mut out = Vec::new();
    if app.is_empty() {
        return out;
    }
    if let Ok(ids) = ids(&app) {
        for id in ids {
            let id = id.to_lowercase();
            let last = id.rsplit(['.', '_']).next().unwrap_or(&id).to_string();
            out.push(id.clone());
            if !["client", "writer", "calc", "impress", "files", "editor"].contains(&last.as_str()) {
                out.push(last);
            }
        }
        if ["word", "excel", "powerpoint"].contains(&app.as_str()) {
            out.push("soffice".into());
        }
    } else {
        out.push(app);
    }
    out
}

/// The parts of a `.desktop` file that matter here.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Entry {
    pub exec: String,
    pub terminal: bool,
    pub hidden: bool,
    pub application: bool,
}

/// Reads the `[Desktop Entry]` section.
pub fn parse(text: &str) -> Entry {
    let mut e = Entry::default();
    let mut inside = false;
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') {
            inside = line == "[Desktop Entry]";
            continue;
        }
        let Some((key, value)) = line.split_once('=').filter(|_| inside && !line.starts_with('#')) else {
            continue;
        };
        let value = value.trim();
        let yes = value.eq_ignore_ascii_case("true");
        match key.trim() {
            "Exec" => e.exec = value.into(),
            "Terminal" => e.terminal = yes,
            "Hidden" => e.hidden = yes,
            "Type" => e.application = value == "Application",
            _ => {}
        }
    }
    e
}

/// `Exec` as a program and its arguments, by the Desktop Entry rules: quotes and backslashes are resolved, the places
/// for files and links (`%f`, `%U`) are left out because nothing is passed.
fn arguments(exec: &str) -> Result<Vec<String>, String> {
    let mut out = Vec::new();
    let mut chars = exec.chars().peekable();
    loop {
        while chars.next_if(|c| c.is_whitespace()).is_some() {}
        if chars.peek().is_none() {
            return Ok(out);
        }
        let (mut arg, mut quoted, mut code_only) = (String::new(), false, false);
        while let Some(c) = chars.next() {
            match c {
                '"' => quoted = !quoted,
                '\\' if quoted => arg.extend(chars.next()),
                '%' => match chars.next() {
                    Some('%') => arg.push('%'),
                    _ => code_only = true,
                },
                c if c.is_whitespace() && !quoted => break,
                c => arg.push(c),
            }
        }
        if quoted {
            return Err("its start line has an open quote".into());
        }
        // "@@u %u @@" marks files that are handed into a Flatpak app.
        if !((arg.is_empty() && code_only) || arg.starts_with("@@")) {
            out.push(arg);
        }
    }
}

/// The program and arguments to start, or why this entry isn't used.
pub fn command(e: &Entry) -> Result<Vec<String>, String> {
    if !e.application || e.hidden || e.exec.is_empty() {
        return Err("it isn't an app that can be started".into());
    }
    if e.terminal {
        return Err("it runs in a terminal".into());
    }
    let args = arguments(&e.exec)?;
    // `env NAME=value program` is how Snap starts its apps.
    let mut real = args.iter().map(String::as_str).peekable();
    let base = |p: &str| p.rsplit('/').next().unwrap_or("").to_lowercase();
    if real.peek().is_some_and(|p| base(p) == "env") {
        real.next();
        while real.next_if(|a| a.contains('=') && !a.starts_with('-')).is_some() {}
    }
    let program = base(real.next().unwrap_or(""));
    const REFUSED: &[&str] = &[
        "", "env", "sh", "bash", "dash", "zsh", "fish", "csh", "ksh", "sudo", "pkexec", "su", "doas", "xterm",
        "x-terminal-emulator", "perl", "ruby", "node", "nohup", "setsid", "xargs", "eval", "exec",
    ];
    if REFUSED.contains(&program.as_str()) || program.starts_with("python") || program.starts_with('-') {
        return Err("it is started through a shell or a script".into());
    }
    Ok(args)
}

/// Where `.desktop` files are, first the system's own list in the order the system uses it.
pub fn folders(env: impl Fn(&str) -> Option<String>) -> Vec<PathBuf> {
    let get = |k: &str| env(k).filter(|v| !v.trim().is_empty());
    let home = get("HOME").unwrap_or_default();
    let mut out = vec![PathBuf::from(get("XDG_DATA_HOME").unwrap_or(format!("{home}/.local/share")))];
    let shared = get("XDG_DATA_DIRS").unwrap_or("/usr/local/share:/usr/share".into());
    out.extend(shared.split(':').filter(|d| d.starts_with('/')).map(PathBuf::from));
    out.push("/var/lib/snapd/desktop".into());
    out.push("/var/lib/flatpak/exports/share".into());
    out.retain(|d| d.has_root());
    let mut unique: Vec<PathBuf> = Vec::new();
    for d in out.into_iter().map(|d| d.join("applications")) {
        if !unique.contains(&d) {
            unique.push(d);
        }
    }
    unique
}

/// How to start `app` on this computer.
pub fn find(app: &str, folders: &[PathBuf]) -> Result<Vec<String>, String> {
    let mut why = String::new();
    for id in ids(app)? {
        for dir in folders {
            let file: PathBuf = Path::new(dir).join(format!("{id}.desktop"));
            let Ok(text) = std::fs::read_to_string(&file) else { continue };
            match command(&parse(&text)) {
                Ok(args) => return Ok(args),
                Err(e) => why = format!(" ({id} was found, but {e})"),
            }
        }
    }
    Err(format!("{app} isn't installed on this computer{why}."))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(exec: &str) -> Entry {
        parse(&format!("[Desktop Entry]\nType=Application\nExec={exec}\n[Desktop Action new]\nExec=other\nTerminal=true"))
    }

    #[test]
    fn every_app_word_works_on_linux_too() {
        for (word, _) in gates::APPS {
            assert!(ids(word).is_ok_and(|l| !l.is_empty()), "{word}");
            assert!(!words(word).is_empty(), "{word}");
        }
        assert!(ids("xterm").is_err() && ids("bash").is_err() && ids("").is_err());
        assert_eq!(words("Inkscape"), ["inkscape"]);
        assert!(words("files").contains(&"nautilus".to_string()));
        assert!(words(" ").is_empty());
    }

    #[test]
    fn start_lines_are_taken_apart_without_a_shell() {
        assert_eq!(command(&entry("gedit %U")).unwrap(), ["gedit"]);
        assert_eq!(command(&entry("\"/opt/My App/run\" --new \"a \\\"b\\\"\" 50%%")).unwrap(), ["/opt/My App/run", "--new", "a \"b\"", "50%"]);
        assert_eq!(command(&entry("app; rm -rf ~")).unwrap(), ["app;", "rm", "-rf", "~"], "only odd words, no command");
        assert_eq!(
            command(&entry("/usr/bin/flatpak run --command=firefox org.mozilla.firefox @@u %u @@")).unwrap(),
            ["/usr/bin/flatpak", "run", "--command=firefox", "org.mozilla.firefox"]
        );
        assert!(command(&entry("env BAMF=/x.desktop /snap/bin/firefox %u")).is_ok());
    }

    #[test]
    fn shells_scripts_and_terminal_apps_are_refused() {
        for bad in ["sh -c 'x'", "/bin/bash x", "env sh -c x", "env A=1 bash", "python3 /x.py", "sudo gedit", "pkexec gedit", "\"open", ""] {
            assert!(command(&entry(bad)).is_err(), "{bad}");
        }
        let terminal = parse("[Desktop Entry]\nType=Application\nExec=nano\nTerminal=true");
        assert!(command(&terminal).is_err());
        assert!(command(&parse("[Desktop Entry]\nType=Link\nExec=x")).is_err());
        assert!(command(&parse("[Desktop Entry]\nType=Application\nHidden=true\nExec=x")).is_err());
    }

    #[test]
    fn finds_the_first_installed_app() {
        let dir = std::env::temp_dir().join(format!("viola-launch-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("gedit.desktop"), "[Desktop Entry]\nType=Application\nExec=gedit %U").unwrap();
        let folders = vec![dir.clone()];
        assert_eq!(find("notepad", &folders).unwrap(), ["gedit"]);
        assert!(find("vlc", &folders).unwrap_err().contains("isn't installed"));
        assert!(find("xterm", &folders).unwrap_err().starts_with("Refused"));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn folders_in_the_systems_order() {
        let f = folders(|k| match k {
            "HOME" => Some("/home/me".into()),
            "XDG_DATA_DIRS" => Some("/usr/share:/usr/share:relative".into()),
            _ => None,
        });
        assert!(f[0].ends_with("applications") && f[0].starts_with("/home/me/.local/share"));
        assert_eq!(f.iter().filter(|d| d.starts_with("/usr/share")).count(), 1);
        assert!(!f.iter().any(|d| d.starts_with("relative")));
    }
}
