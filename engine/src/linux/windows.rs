//! The open windows as Viola sees them: which one to work in, which ones a name means, and the line that tells the
//! model what else is open. The list comes from the display server, top window first.

use super::{launch, proc::Owner, rules};
use crate::gates::Verdict;
use crate::screen::tidy;

/// Left, top, width, height in screen pixels.
pub type Rect = [i32; 4];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Win {
    pub id: u32,
    /// The program behind it; None when it can't be found out, and then it is never used.
    pub owner: Option<Owner>,
    pub names: Vec<String>,
    pub title: String,
    /// The app's own part, without the frame.
    pub rect: Rect,
    pub minimized: bool,
    /// A panel, desktop background, tooltip, menu or splash: not a window to work in.
    pub furniture: bool,
}

impl Win {
    pub fn verdict(&self) -> Verdict {
        if self.owner.is_none() {
            return rules::verdict(&[], &self.title);
        }
        rules::verdict(&self.names, &self.title)
    }

    /// The program's name, for `Screen::app`.
    pub fn app(&self) -> String {
        self.names.first().cloned().unwrap_or_else(|| "unknown".into())
    }

    pub fn is_browser(&self) -> bool {
        rules::is_browser(&self.names)
    }

    fn is_place(&self) -> bool {
        !self.furniture && !rules::is_shell(&self.names) && !self.title.trim().is_empty()
    }

    /// Something that only happens to be in front, such as the terminal Viola was started from: she goes on in the
    /// window she was using.
    pub fn is_bystander(&self) -> bool {
        !self.is_place() || matches!(self.verdict(), Verdict::Blocked(_))
    }

    pub fn center(&self) -> (i32, i32) {
        (self.rect[0] + self.rect[2] / 2, self.rect[1] + self.rect[3] / 2)
    }

    /// The app's name for people.
    pub fn friendly(&self) -> String {
        let app = self.app();
        let known = [
            ("chrome", "Google Chrome"), ("google-chrome", "Google Chrome"), ("chromium", "Chromium"),
            ("chromium-browser", "Chromium"), ("firefox", "Firefox"), ("firefox-bin", "Firefox"),
            ("firefox-esr", "Firefox"), ("msedge", "Microsoft Edge"), ("nautilus", "Files"), ("dolphin", "Files"),
            ("thunar", "Files"), ("nemo", "Files"), ("caja", "Files"), ("pcmanfm", "Files"),
            ("gnome-text-editor", "Text Editor"), ("gedit", "Text Editor"), ("kwrite", "Text Editor"),
            ("mousepad", "Text Editor"), ("xed", "Text Editor"), ("gnome-calculator", "Calculator"),
            ("kcalc", "Calculator"), ("soffice.bin", "LibreOffice"), ("vlc", "VLC"), ("spotify", "Spotify"),
        ];
        known.iter().find(|(n, _)| *n == app).map_or(app.clone(), |(_, f)| f.to_string())
    }
}

/// Windows a person would call open: with a title, not part of the desktop.
pub fn places(all: &[Win]) -> Vec<&Win> {
    all.iter().filter(|w| w.is_place()).collect()
}

/// The windows of an app, by its program or title, top first.
pub fn of<'a>(all: &'a [Win], app: &str) -> Vec<&'a Win> {
    let words = launch::words(app);
    places(all)
        .into_iter()
        .filter(|w| {
            let title = w.title.to_lowercase();
            // A private window is found by its program only: a title must not give it away.
            let by_title = !matches!(w.verdict(), Verdict::Sensitive);
            words.iter().any(|x| w.names.iter().any(|n| n.contains(x)) || (by_title && title.contains(x)))
        })
        .collect()
}

/// The window to work in: the one in front, unless that is only a bystander; then the last one, then the next.
pub fn pick(all: &[Win], front: Option<u32>, last: Option<u32>, pinned: bool) -> Option<&Win> {
    let find = |id: Option<u32>| id.and_then(|id| all.iter().find(|w| w.id == id));
    let last = find(last);
    if pinned {
        return last;
    }
    let front = find(front);
    if let Some(w) = front.filter(|w| !w.is_bystander()) {
        return Some(w);
    }
    last.filter(|w| !w.minimized)
        .or_else(|| all.iter().find(|w| !w.minimized && !w.is_bystander()))
        .or(front)
}

/// "Other open windows" for the model, with nothing about private ones.
pub fn others_line(all: &[Win], skip: u32) -> String {
    let parts: Vec<String> = places(all)
        .into_iter()
        .filter(|w| w.id != skip && !w.minimized)
        .take(10)
        .map(|w| match w.verdict() {
            Verdict::Blocked(_) => format!("{} (frame only)", w.friendly()),
            Verdict::Sensitive => "(private window)".into(),
            Verdict::Allowed => format!("{}: {}", w.friendly(), tidy(&w.title, 50)),
        })
        .collect();
    format!(
        "Other open windows (top first; switch with window front, move away with minimize): {}",
        if parts.is_empty() { "none".into() } else { parts.join(" | ") }
    )
}

/// One line for `viola windows`.
pub fn listed(w: &Win) -> String {
    let (mark, title) = match w.verdict() {
        Verdict::Allowed => ("ok     ", tidy(&w.title, 70)),
        Verdict::Blocked(_) => ("blocked", "(hidden)".into()),
        Verdict::Sensitive => ("private", "(hidden)".into()),
    };
    let name = if w.owner.is_none() { "unknown program".into() } else { w.friendly() };
    format!("  [{mark}] {name:<22} {title}")
}

#[cfg(test)]
pub mod tests {
    use super::*;

    pub fn win(id: u32, name: &str, title: &str) -> Win {
        Win {
            id,
            owner: Some(Owner { pid: id, start: 1 }),
            names: vec![name.into()],
            title: title.into(),
            rect: [100, 100, 400, 300],
            minimized: false,
            furniture: false,
        }
    }

    #[test]
    fn works_in_front_but_not_in_the_terminal() {
        let all = [win(1, "xterm", "me@pc"), win(2, "firefox", "News"), win(3, "gedit", "a.txt")];
        assert_eq!(pick(&all, Some(3), None, false).unwrap().id, 3);
        assert_eq!(pick(&all, Some(1), None, false).unwrap().id, 2, "the next real window");
        assert_eq!(pick(&all, Some(1), Some(3), false).unwrap().id, 3, "the one she was using");
        assert_eq!(pick(&all, Some(2), Some(3), true).unwrap().id, 3, "pinned");
        assert!(pick(&all, Some(2), Some(9), true).is_none(), "the pinned window has closed");
        assert_eq!(pick(&all[..1], Some(1), None, false).unwrap().id, 1, "then it says blocked");
        assert!(pick(&[], None, None, false).is_none());
    }

    #[test]
    fn a_private_window_in_front_is_shown_as_private_and_not_skipped() {
        let all = [win(1, "keepassxc", "Vault"), win(2, "gedit", "a.txt")];
        assert_eq!(pick(&all, Some(1), Some(2), false).unwrap().id, 1);
    }

    #[test]
    fn finds_an_apps_windows() {
        let mut desk = win(4, "nautilus", "Desktop");
        desk.furniture = true;
        let all = [win(1, "nautilus", "Home"), win(2, "gedit", "chrome notes"), win(3, "chrome", "x"), desk];
        let ids = |app: &str| of(&all, app).iter().map(|w| w.id).collect::<Vec<_>>();
        assert_eq!(ids("files"), [1]);
        assert_eq!(ids("chrome"), [2, 3]);
        assert_eq!(ids("notepad"), [2]);
        assert_eq!(ids(""), [] as [u32; 0]);
        let secret = [win(1, "firefox", "My Bank - account 123")];
        assert!(of(&secret, "account 123").is_empty(), "a private title can't be searched");
        assert_eq!(of(&secret, "firefox").len(), 1);
    }

    #[test]
    fn nothing_private_in_the_lines() {
        let mut unknown = win(5, "", "secret plan");
        unknown.owner = None;
        let all = [
            win(1, "gedit", "a.txt"),
            win(2, "firefox", "Sign in to Bank 4711"),
            win(3, "xterm", "root@host"),
            win(4, "vlc", "film"),
            unknown,
        ];
        let line = others_line(&all, 1);
        assert!(line.contains("(private window)") && line.contains("xterm (frame only)") && line.contains("VLC: film"));
        for hidden in ["4711", "root@host", "secret plan"] {
            assert!(!line.contains(hidden), "{line}");
            assert!(!all.iter().any(|w| listed(w).contains(hidden)));
        }
        assert!(others_line(&all[..1], 1).ends_with("none"));
    }
}
