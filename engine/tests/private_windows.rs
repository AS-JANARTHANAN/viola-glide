//! Windows that are never read or used, whatever a model asks for.
use viola_agent::gates::{is_private_title, is_secret_field, verdict, Verdict, OFF_LIMITS, SENSITIVE_APPS};

#[test]
fn programs_that_can_do_anything_are_off_limits() {
    for exe in OFF_LIMITS {
        assert_eq!(verdict(&exe.to_uppercase(), "any title"), Verdict::Blocked(exe.to_string()));
    }
    assert!(verdict("cmd.exe", "").message().contains("off-limits"));
}

#[test]
fn password_programs_are_hidden() {
    for exe in SENSITIVE_APPS {
        assert_eq!(verdict(exe, "Notes"), Verdict::Sensitive);
    }
    assert!(!verdict("keepass.exe", "My vault").message().contains("vault"), "not even its title is told");
}

#[test]
fn private_pages_are_hidden() {
    for title in ["Sign in - Example", "Log in", "Signing in to your account", "Signing you in...", "Your OTP", "Net Banking", "New incognito tab", "InPrivate", "Google Pay", "My wallet", "Forgot password", "கடவுச்சொல் மாற்று"] {
        assert_eq!(verdict("chrome.exe", title), Verdict::Sensitive, "{title}");
        assert!(is_private_title(title));
    }
}

#[test]
fn ordinary_windows_are_fine() {
    for (exe, title) in [("chrome.exe", "Weather today"), ("notepad.exe", "ideas.txt"), ("explorer.exe", "Pictures"), ("winword.exe", "Signing the lease"), ("chrome.exe", "Embankment walk"), ("chrome.exe", "Our blog in Tamil"), ("chrome.exe", "Catalog index")] {
        assert!(verdict(exe, title).is_allowed(), "{title}");
    }
}

#[test]
fn secret_fields_are_never_read() {
    for label in ["Password", "Enter OTP", "PIN", "CVV", "Card number", "One-time code", "கடவுச்சொல்"] {
        assert!(is_secret_field(label, false), "{label}");
    }
    assert!(is_secret_field("Name", true), "Windows itself says it is a password");
    for label in ["Name", "Pinned notes", "Search", "Opinion"] {
        assert!(!is_secret_field(label, false), "{label}");
    }
}
