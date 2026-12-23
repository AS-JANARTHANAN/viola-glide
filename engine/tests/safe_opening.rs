//! What may be opened: web pages, folders, documents and a short list of ordinary apps. Never a program or a script.
use viola_agent::gates::{app_exe, check_line, check_path, check_url, key_sequence, APPS, KEYS, NOT_OPENED};

#[test]
fn documents_and_folders() {
    for path in [r"C:\Pictures", r"C:\Notes\plan.docx", r"D:\clip.mp4", "song.MP3"] {
        assert!(check_path(path).is_ok(), "{path}");
    }
    for ext in ["exe", "bat", "cmd", "ps1", "msi", "vbs", "js", "scr", "lnk", "reg", "hta", "py", "jar", "url"] {
        assert!(NOT_OPENED.contains(&ext), "{ext}");
    }
    for ext in NOT_OPENED {
        assert!(check_path(&format!(r"C:\x\file.{ext}")).is_err(), "{ext}");
        assert!(check_path(&format!(r" C:\x\plan.pdf.{} ", ext.to_uppercase())).is_err(), "{ext}");
    }
}

#[test]
fn web_pages() {
    for url in ["https://example.com", "http://localhost:8080/a", "https://[::1]:3000/", "HTTPS://example.com/?q=a%20b"] {
        assert!(check_url(url).is_ok(), "{url}");
    }
    for url in ["example.com", "file:///C:/x", "ftp://example.com", "https://", "https://a@b.example", "https://a..b", "https://example.com:0", "https://example.com:99999", "https://exa%6Dple.com", "https://example.com/\u{202e}x"] {
        assert!(check_url(url).is_err(), "{url}");
    }
    assert!(check_url(&format!("https://example.com/{}", "a".repeat(4000))).is_err());
}

#[test]
fn ordinary_apps() {
    for (name, exe) in APPS {
        assert_eq!(app_exe(&format!(" {} ", name.to_uppercase())), Ok(*exe));
    }
    let said = app_exe("registry editor").unwrap_err();
    assert!(said.contains("notepad") && said.contains("spotify"), "it says what it can open");
}

#[test]
fn keys_by_name_only() {
    for (name, keys) in KEYS {
        assert_eq!(key_sequence(name), Ok(*keys));
    }
    assert_eq!(key_sequence("Ctrl + L"), Ok("{Ctrl}l"));
    for keys in ["win+r", "alt+f4", "ctrl+shift+esc", "delete", "", "{Win}r"] {
        assert!(key_sequence(keys).is_err(), "{keys}");
    }
}

#[test]
fn the_address_bar_of_explorer_starts_nothing() {
    assert!(check_line("explorer.exe", "python notes.py").is_err());
    assert!(check_line("explorer.exe", r"C:\Pictures").is_ok());
    assert!(check_line("explorer.exe", "nodes").is_ok());
    assert!(check_line("notepad.exe", "python notes.py").is_ok(), "it is only text there");
}
