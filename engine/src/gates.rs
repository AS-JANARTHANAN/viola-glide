//! Safety gates. These run on the machine, in code, before any action: never in a prompt, so a model
//! (or a prompt injection on a web page) cannot talk its way past them.
//!
//! - Off-limits apps (terminals, code editors, Task Manager, Registry...) are never read or operated.
//! - Sensitive windows (password managers, sign-in prompts, private browsing, banking/UPI pages) are hidden completely.
//! - Password, OTP, PIN and card fields are never read or typed into.
//! - Anything that sends, posts, deletes, installs, buys, submits or changes settings needs the user's yes.
//! - Payments are always refused.
//! - Programs and scripts are never started: only folders, documents, web links and a short list of ordinary apps.

use std::sync::OnceLock;

use regex::Regex;

/// Never read or operated (lower-case exe names).
pub const OFF_LIMITS: &[&str] = &[
    "claude.exe",
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "conhost.exe",
    "openconsole.exe",
    "code.exe",
    "antigravity.exe",
    "cursor.exe",
    "windsurf.exe",
    "taskmgr.exe",
    "regedit.exe",
    "mmc.exe",
    "mstsc.exe",
    "systemsettings.exe",
    "control.exe",
    "devenv.exe",
    "idea64.exe",
    "studio64.exe",
    "viola.exe",
    "violadesktop.exe",
];

/// Hidden completely: no text, no screenshot.
pub const SENSITIVE_APPS: &[&str] = &[
    "credentialuibroker.exe",
    "consent.exe",
    "logonui.exe",
    "lockapp.exe",
    "keepass.exe",
    "keepassxc.exe",
    "1password.exe",
    "bitwarden.exe",
    "lastpass.exe",
    "dashlane.exe",
    "authy.exe",
];

/// Browsers get special handling (tabs line, page document, URL).
pub const BROWSERS: &[&str] = &[
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
];

/// Never opened with `open_path`, even when asked: these would run code.
pub const NOT_OPENED: &[&str] = &[
    "exe",
    "bat",
    "cmd",
    "ps1",
    "msi",
    "vbs",
    "js",
    "jse",
    "wsf",
    "scr",
    "com",
    "lnk",
    "reg",
    "hta",
    "cpl",
    "jar",
    "py",
    "pyw",
    "sh",
    "psm1",
    "msix",
    "appx",
    "appinstaller",
    "application",
    "url",
];

/// Ordinary apps the agent may start (`open_app`), by the words people use for them.
pub const APPS: &[(&str, &str)] = &[
    ("chrome", "chrome.exe"),
    ("google chrome", "chrome.exe"),
    ("edge", "msedge.exe"),
    ("microsoft edge", "msedge.exe"),
    ("firefox", "firefox.exe"),
    ("notepad", "notepad.exe"),
    ("calculator", "calc.exe"),
    ("calc", "calc.exe"),
    ("paint", "mspaint.exe"),
    ("explorer", "explorer.exe"),
    ("file explorer", "explorer.exe"),
    ("files", "explorer.exe"),
    ("vlc", "vlc.exe"),
    ("spotify", "spotify.exe"),
    ("word", "winword.exe"),
    ("excel", "excel.exe"),
    ("powerpoint", "powerpnt.exe"),
];

/// Named keys the agent may press, and the `uiautomation` key syntax for each.
pub const KEYS: &[(&str, &str)] = &[
    ("enter", "{Enter}"),
    ("tab", "{Tab}"),
    ("escape", "{Esc}"),
    ("backspace", "{Back}"),
    ("up", "{Up}"),
    ("down", "{Down}"),
    ("left", "{Left}"),
    ("right", "{Right}"),
    ("pageup", "{PageUp}"),
    ("pagedown", "{PageDown}"),
    ("home", "{Home}"),
    ("end", "{End}"),
    ("ctrl+l", "{Ctrl}l"),
    ("ctrl+t", "{Ctrl}t"),
    ("ctrl+f", "{Ctrl}f"),
    ("ctrl+w", "{Ctrl}w"),
    ("ctrl+a", "{Ctrl}a"),
    ("alt+left", "{Alt}{Left}"),
    ("alt+right", "{Alt}{Right}"),
    ("ctrl+tab", "{Ctrl}{Tab}"),
    ("f5", "{F5}"),
    ("ctrl+z", "{Ctrl}z"),
];

fn re(cell: &'static OnceLock<Regex>, pattern: &str) -> &'static Regex {
    cell.get_or_init(|| Regex::new(pattern).expect("valid gate regex"))
}

fn sensitive_title() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)private browsing|private window|தனிப்பட்ட சாளரம்|கடவுச்சொல்|வங்கி|inprivate|incognito|password|passkey|sign[ -]?in(?:[^g]|$)|\bsigning (?:you )?in\b|\blog[ -]?in|login|\botp\b|net ?banking|internet banking|\bbank\b|\bupi\b|paytm|phonepe|google pay|\bgpay\b|bhim|razorpay|wallet|aadhaar|\bpan card\b|credential|keychain",
    )
}

fn payment() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)\bupi\b|credit card|debit card|\bcard\b|net ?banking|wallet|\bemi\b|pay now|pay ₹|make payment|பணம் செலுத்த|கட்டணம் செலுத்த",
    )
}

fn cash_on_delivery() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(&R, r"(?i)cash on delivery|pay on delivery")
}

fn risky() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)\b(send|post|publish|tweet|reply all|delete|remove|uninstall|install|buy|purchase|place (your )?order|checkout|check out|pay|submit|transfer|format|reset|sign out|log ?out|discard|empty|erase|confirm|apply|save changes|unsubscribe|accept|agree|allow)\b|அனுப்பு|நீக்கு|அழி|வாங்கு|சமர்ப்பி|அனுமதி|நிறுவு|வெளியிடு",
    )
}

fn secret_field() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)கடவுச்சொல்|ஒருமுறை கடவுச்சொல்|ஓடிபி|password|passcode|\botp\b|\bpin\b|cvv|card number|security code|one[- ]time",
    )
}

/// May the agent read and operate this window?
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Verdict {
    Allowed,
    /// Off-limits app: only its frame (minimize, bring to front) may be touched, never its contents.
    Blocked(String),
    /// Sensitive window: nothing about it leaves the machine, not even its title.
    Sensitive,
}

impl Verdict {
    pub fn is_allowed(&self) -> bool {
        matches!(self, Verdict::Allowed)
    }

    /// The line the model sees instead of the window's contents.
    pub fn message(&self) -> String {
        match self {
            Verdict::Allowed => String::new(),
            Verdict::Blocked(exe) => {
                format!("BLOCKED: {exe} is off-limits; the agent never reads or operates it.")
            }
            Verdict::Sensitive => "SENSITIVE WINDOW HIDDEN (passwords, banking or private browsing): the agent can't see or touch it.".into(),
        }
    }
}

/// Decide from the window's exe name (any case) and title.
pub fn verdict(exe: &str, title: &str) -> Verdict {
    let exe = exe.to_ascii_lowercase();
    if OFF_LIMITS.contains(&exe.as_str()) {
        return Verdict::Blocked(exe);
    }
    if SENSITIVE_APPS.contains(&exe.as_str()) || sensitive_title().is_match(title) {
        return Verdict::Sensitive;
    }
    Verdict::Allowed
}

/// A title that would reveal something private (used for tab names and other windows' titles).
pub fn is_private_title(title: &str) -> bool {
    sensitive_title().is_match(title)
}

pub fn is_browser(exe: &str) -> bool {
    BROWSERS.contains(&exe.to_ascii_lowercase().as_str())
}

/// May the agent press the element labelled `label`? `approved` is the user's yes for exactly this element.
/// Choosing an option (a radio button, list item or tab) only selects it: a quiz answer "Delete" or a
/// list entry "Send later" does nothing by itself. Payments stay refused; consent ("I accept", "I agree")
/// still needs the user's yes.
pub fn check_select(label: &str, approved: bool) -> Result<(), String> {
    if payment().is_match(label) && !cash_on_delivery().is_match(label) {
        return Err(format!("Refused: \"{label}\" is a payment option (never)."));
    }
    if consent().is_match(label) && !approved {
        return Err(format!(
            "Refused: \"{label}\" needs the user's yes first (send confirm)."
        ));
    }
    Ok(())
}

fn consent() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(&R, r"(?i)\b(accept|agree|allow|consent|terms)\b")
}

pub fn check_tap(label: &str, approved: bool) -> Result<(), String> {
    if payment().is_match(label) && !cash_on_delivery().is_match(label) {
        return Err(format!("Refused: \"{label}\" is a payment option (never)."));
    }
    let is_risky = risky().is_match(label);
    if is_risky && !approved {
        return Err(format!(
            "Refused: \"{label}\" needs the user's yes first (send confirm)."
        ));
    }
    if approved && !is_risky {
        return Err("Refused: the approval is only for the element the user approved.".into());
    }
    Ok(())
}

/// Does pressing this element need the user's yes?
pub fn needs_approval(label: &str) -> bool {
    risky().is_match(label)
}

/// May the agent type into the field labelled `label`?
pub fn check_type(label: &str, is_password: bool) -> Result<(), String> {
    if is_password || secret_field().is_match(label) {
        return Err(
            "Refused: the agent never types into password, OTP, PIN or card fields.".into(),
        );
    }
    Ok(())
}

/// Is this a field whose value must never be read?
pub fn is_secret_field(label: &str, is_password: bool) -> bool {
    is_password || secret_field().is_match(label)
}

/// The `uiautomation` key sequence for an allowed named key.
pub fn key_sequence(keys: &str) -> Result<&'static str, String> {
    let wanted: String = keys
        .to_ascii_lowercase()
        .chars()
        .filter(|c| !c.is_whitespace())
        .collect();
    KEYS.iter()
        .find(|(name, _)| *name == wanted)
        .map(|(_, seq)| *seq)
        .ok_or_else(|| {
            let names: Vec<&str> = KEYS.iter().map(|(n, _)| *n).collect();
            format!("Refused: only these keys: {}.", names.join(", "))
        })
}

/// The exe for an allowed app name.
pub fn app_exe(app: &str) -> Result<&'static str, String> {
    let wanted = app.trim().to_ascii_lowercase();
    APPS.iter()
        .find(|(name, _)| *name == wanted)
        .map(|(_, exe)| *exe)
        .ok_or_else(|| {
            let mut names: Vec<&str> = APPS.iter().map(|(n, _)| *n).collect();
            names.sort_unstable();
            names.dedup();
            format!(
                "Refused: the agent only opens these apps: {}.",
                names.join(", ")
            )
        })
}

/// Only web links may be opened with `open_url`, and none that hides where it goes ("https://bank.example@evil.example") or has
/// invisible or broken characters. The same rules as `agent/links.py`; `tests/links.json` checks both.
pub fn check_url(url: &str) -> Result<(), String> {
    let u = url.trim();
    let Some((scheme, rest)) = u.split_once("://") else {
        return Err("Refused: only http(s) web links.".into());
    };
    if !["http", "https"].contains(&scheme.to_ascii_lowercase().as_str()) {
        return Err("Refused: only http(s) web links.".into());
    }
    if u.chars().count() > 4000 || hides(u) {
        return Err("Refused: this link has hidden characters in it.".into());
    }
    let netloc = rest.split(['/', '?', '#']).next().unwrap_or_default();
    if netloc.contains(['@', '%', '\\']) {
        return Err("Refused: this link hides where it really goes.".into());
    }
    let bad = || Err("Refused: this isn't a proper web address.".to_string());
    let (host, port) = if let Some(inside) = netloc.strip_prefix('[') {
        match inside.split_once(']') {
            Some((h, p)) if h.parse::<std::net::Ipv6Addr>().is_ok() => (h, p.strip_prefix(':')),
            _ => return bad(),
        }
    } else {
        match netloc.split_once(':') {
            Some((h, p)) => (h, Some(p)),
            None => (netloc, None),
        }
    };
    if host.is_empty() || host.contains("..") || host.chars().any(char::is_whitespace) {
        return bad();
    }
    match port {
        Some(p) if !p.parse::<u16>().is_ok_and(|n| n > 0) => bad(),
        _ => Ok(()),
    }
}

/// Control characters and marks that turn text round, as they are or written as %XX.
fn hides(url: &str) -> bool {
    let bytes = url.as_bytes();
    let mut plain = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        let hex = bytes
            .get(i + 1..i + 3)
            .and_then(|h| std::str::from_utf8(h).ok())
            .and_then(|h| u8::from_str_radix(h, 16).ok());
        match (bytes[i], hex) {
            (b'%', Some(b)) => {
                // a written-out line end or tab belongs to a text that is passed on; nothing else below a space does
                plain.push(if b"\n\r\t".contains(&b) { b' ' } else { b });
                i += 3;
            }
            (b, _) => {
                plain.push(b);
                i += 1;
            }
        }
    }
    String::from_utf8_lossy(&plain).chars().any(|c| {
        c.is_control()
            || matches!(c, '\u{200b}'..='\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{feff}')
    })
}

/// File Explorer's address bar starts what is typed there, so a line that begins with a program that runs commands is refused.
/// (Terminals themselves are off-limits as a whole.)
pub fn check_line(exe: &str, text: &str) -> Result<(), String> {
    static R: OnceLock<Regex> = OnceLock::new();
    let starts = re(
        &R,
        r#"(?i)^[\s"'&]*(?:[^\s"']*[\\/])?(?:cmd|powershell|pwsh|wt|bash|wsl|mshta|cscript|wscript|rundll32|regsvr32|msiexec|python[w3]?|node)(?:\.exe)?(?:["'\s]|$)"#,
    );
    if exe.eq_ignore_ascii_case("explorer.exe") && starts.is_match(text) {
        return Err("Refused: the agent never starts programs from the address bar.".into());
    }
    Ok(())
}

/// Folders and documents only: never programs, scripts or shortcuts.
pub fn check_path(path: &str) -> Result<(), String> {
    let p = std::path::Path::new(path.trim());
    let ext = p
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();
    if NOT_OPENED.contains(&ext.as_str()) {
        return Err("Refused: the agent never starts programs or scripts.".into());
    }
    Ok(())
}

/// Dragging in File Explorer moves files: the user does that.
pub fn check_drag(exe: &str) -> Result<(), String> {
    if exe.eq_ignore_ascii_case("explorer.exe") {
        Err("Refused: dragging in File Explorer moves files; the user does that.".into())
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn multilingual_protection() {
        assert!(super::is_private_title("வங்கி"));
        assert!(super::is_private_title("Firefox Private Browsing"));
        assert!(super::check_type("கடவுச்சொல்", false).is_err());
        assert!(super::check_tap("அனுப்பு", false).is_err());
        assert!(super::check_tap("பணம் செலுத்த", true).is_err());
        assert!(!super::verdict("ViolaDesktop.exe", "Viola").is_allowed());
    }
    use super::*;

    #[test]
    fn links_like_the_python_side() {
        let cases: serde_json::Value =
            serde_json::from_str(include_str!("../../agent/tests_links.json")).expect("valid cases");
        for (url, good) in cases.as_object().expect("an object") {
            assert_eq!(check_url(url).is_ok(), good.as_bool().unwrap(), "{url}");
        }
        assert!(check_url(&format!("https://example.com/{}", "a".repeat(5000))).is_err());
    }

    #[test]
    fn no_program_from_the_address_bar() {
        for line in ["cmd", "CMD.exe /k dir", "\"powershell\" ls", r"C:\Windows\System32\cmd.exe", "python x.py", "wt"] {
            assert!(check_line("explorer.exe", line).is_err(), "{line}");
        }
        for line in ["Downloads", r"C:\Users", "cmder notes", "command list", "node_modules", "wtf.txt", ""] {
            assert!(check_line("Explorer.EXE", line).is_ok(), "{line}");
        }
        assert!(check_line("notepad.exe", "cmd is a program").is_ok());
    }

    #[test]
    fn off_limits_and_sensitive_windows() {
        assert!(matches!(
            verdict("WindowsTerminal.exe", "PowerShell"),
            Verdict::Blocked(_)
        ));
        assert!(matches!(
            verdict("code.exe", "main.rs"),
            Verdict::Blocked(_)
        ));
        assert_eq!(verdict("bitwarden.exe", "Vault"), Verdict::Sensitive);
        assert_eq!(
            verdict("chrome.exe", "Sign in - Google Accounts"),
            Verdict::Sensitive
        );
        assert_eq!(
            verdict("msedge.exe", "New InPrivate tab"),
            Verdict::Sensitive
        );
        assert_eq!(
            verdict("chrome.exe", "HDFC Bank NetBanking"),
            Verdict::Sensitive
        );
        assert_eq!(
            verdict("notepad.exe", "notes.txt - Notepad"),
            Verdict::Allowed
        );
        assert_eq!(verdict("chrome.exe", "Rust docs"), Verdict::Allowed);
    }

    #[test]
    fn sensitive_verdict_never_echoes_the_title() {
        let v = verdict("chrome.exe", "Sign in to MyBank account 12345");
        assert!(!v.message().contains("12345"));
    }

    #[test]
    fn payments_are_always_refused() {
        assert!(check_tap("Pay now", false).is_err());
        assert!(check_tap("Pay now", true).is_err());
        assert!(check_tap("UPI", true).is_err());
        assert!(check_tap("Credit card", false).is_err());
        assert!(check_tap("Cash on Delivery", false).is_ok());
    }

    #[test]
    fn choosing_an_option_is_not_doing_it() {
        assert!(check_select("Delete", false).is_ok());
        assert!(check_select("Send later", false).is_ok());
        assert!(check_select("I accept the terms", false).is_err());
        assert!(check_select("Pay with card", true).is_err());
    }

    #[test]
    fn risky_buttons_need_approval_and_approval_is_narrow() {
        assert!(check_tap("Send", false).is_err());
        assert!(check_tap("Send", true).is_ok());
        assert!(check_tap("Delete", false).is_err());
        assert!(check_tap("Place your order", false).is_err());
        assert!(check_tap("Accept all cookies", false).is_err());
        assert!(check_tap("Next", false).is_ok());
        // An approval cannot be spent on a harmless-looking element.
        assert!(check_tap("Next", true).is_err());
        // Word boundaries: "Sender" and "Posts" tabs are not risky actions.
        assert!(check_tap("Sender", false).is_ok());
        assert!(check_tap("Postscript", false).is_ok());
    }

    #[test]
    fn secret_fields_are_never_typed_into() {
        assert!(check_type("Password", false).is_err());
        assert!(check_type("Enter OTP", false).is_err());
        assert!(check_type("Card number", false).is_err());
        assert!(check_type("Search", true).is_err());
        assert!(check_type("Search", false).is_ok());
        assert!(check_type("Spinach", false).is_ok()); // "pin" only as a word
    }

    #[test]
    fn keys_are_an_allowlist() {
        assert_eq!(key_sequence("Enter").unwrap(), "{Enter}");
        assert_eq!(key_sequence("ctrl + l").unwrap(), "{Ctrl}l");
        assert_eq!(key_sequence("alt+left").unwrap(), "{Alt}{Left}");
        assert!(key_sequence("win+r").is_err());
        assert!(key_sequence("alt+f4").is_err());
    }

    #[test]
    fn apps_urls_and_paths() {
        assert_eq!(app_exe("Chrome").unwrap(), "chrome.exe");
        assert!(app_exe("cmd").is_err());
        assert!(app_exe("powershell").is_err());
        assert!(check_url("https://example.com").is_ok());
        assert!(check_url("file:///C:/Windows/System32/cmd.exe").is_err());
        assert!(check_url("javascript:alert(1)").is_err());
        assert!(check_path(r"C:\Users\me\Documents").is_ok());
        assert!(check_path(r"C:\Users\me\notes.pdf").is_ok());
        assert!(check_path(r"C:\Users\me\setup.EXE").is_err());
        assert!(check_path(r"C:\Users\me\run.ps1").is_err());
        assert!(check_path(r"C:\Users\me\Desktop\App.lnk").is_err());
        assert!(check_drag("explorer.exe").is_err());
        assert!(check_drag("chrome.exe").is_ok());
    }
}
