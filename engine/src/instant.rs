//! Instant commands: "scroll down", "next tab", "go back", "press enter", "open notepad" run at once, with no
//! model call, through the same gates as every other action. Exact phrasings only: a joining word or
//! punctuation makes it a task for the model; browser shortcuts run only when a browser is in front.

use std::sync::OnceLock;

use regex::Regex;

use crate::action::{Action, Amount};
use crate::gates;

fn re(cell: &'static OnceLock<Regex>, pattern: &str) -> &'static Regex {
    cell.get_or_init(|| Regex::new(pattern).expect("valid instant regex"))
}

/// Words that make a phrase a task for the model rather than an instant command.
fn tasky() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]",
    )
}

fn polite() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)^(?:please\s+|hey\s+viola[,\s]+|viola[,\s]+|can you\s+|could you\s+)+",
    )
}

fn scroll() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)^scroll\s+(up|down)(?:\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more|a\s+page|one\s+page))?$",
    )
}

fn page() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)^(?:page\s+(up|down)|(?:go|move)\s+(up|down)\s+(?:a|one)\s+(?:page|screen))$",
    )
}

fn shortcut() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)^(?:(?P<next_tab>(?:(?:go|switch)\s+)?(?:the\s+)?next\s+tab)|(?P<find>find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?)|(?P<back>(?:go\s+)?back|go\s+back\s+a\s+page)|(?P<forward>go\s+forward)|(?P<reload>(?:reload|refresh)(?:\s+(?:the|this)\s+page)?)|(?P<new_tab>(?:open\s+)?(?:a\s+)?new\s+tab)|(?P<close_tab>close\s+(?:this\s+|the\s+)?tab)|(?P<undo>undo(?:\s+(?:that|it|this))?))$",
    )
}

fn press() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)^(?:press|hit)\s+(?:the\s+)?([a-z0-9+]+)(?:\s+key)?$",
    )
}

fn open() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    re(
        &R,
        r"(?i)^(?:open|start|launch)\s+(?:the\s+|my\s+)?([a-z0-9 .'&+-]{2,40}?)(?:\s+app)?$",
    )
}

pub fn is_browser(app: &str) -> bool {
    let a = app.to_lowercase();
    ["chrome", "msedge", "firefox", "brave", "opera", "vivaldi"]
        .iter()
        .any(|b| a.contains(b))
}

/// The action for an instant command, or None when the goal is a task for the model.
/// `app` is the exe of the window in front (browser shortcuts need a browser).
pub fn instant(goal: &str, app: &str) -> Option<Action> {
    let g = goal.trim().trim_end_matches(['.', '!']);
    let g = polite().replace(g, "");
    let g = g.trim();
    let g = g
        .strip_suffix(" please")
        .or_else(|| g.strip_suffix(" Please"))
        .unwrap_or(g)
        .trim();
    if g.is_empty() || g.len() > 60 {
        return None;
    }
    if let Some(c) = scroll().captures(g) {
        let down = c[1].eq_ignore_ascii_case("down");
        let amount = match c.get(2).map(|m| m.as_str().to_lowercase()) {
            Some(s) if s.contains("bit") || s.contains("little") => Amount::Little,
            Some(s) if s.contains("page") || s == "a lot" => Amount::Page,
            _ => Amount::Normal,
        };
        return Some(Action::Scroll { down, amount });
    }
    if let Some(c) = page().captures(g) {
        let dir = c.get(1).or_else(|| c.get(2))?.as_str().to_lowercase();
        return Some(Action::Scroll {
            down: dir == "down",
            amount: Amount::Page,
        });
    }
    if let Some(c) = shortcut().captures(g) {
        let browser = is_browser(app);
        let keys = if c.name("next_tab").is_some() && browser {
            "ctrl+tab"
        } else if c.name("find").is_some() && browser {
            "ctrl+f"
        } else if c.name("back").is_some() && browser {
            return Some(Action::Back);
        } else if c.name("forward").is_some() && browser {
            "alt+right"
        } else if c.name("reload").is_some() && browser {
            "f5"
        } else if c.name("new_tab").is_some() && browser {
            "ctrl+t"
        } else if c.name("close_tab").is_some() && browser {
            "ctrl+w"
        } else if c.name("undo").is_some() {
            "ctrl+z"
        } else {
            return None; // a browser shortcut outside a browser means something else: ask the model
        };
        return Some(Action::Key { keys: keys.into() });
    }
    // Everything below must be a short exact phrase: joining words mean a task.
    if tasky().is_match(g) {
        return None;
    }
    if let Some(c) = press().captures(g) {
        let k = c[1].to_lowercase();
        let k = match k.as_str() {
            "return" => "enter".to_string(),
            "esc" => "escape".to_string(),
            _ => k,
        };
        return gates::KEYS
            .iter()
            .any(|(name, _)| *name == k)
            .then_some(Action::Key { keys: k });
    }
    if let Some(c) = open().captures(g) {
        let name = c[1].trim().to_lowercase();
        // Only apps Viola knows how to start; "open the report" is a task for the model.
        if gates::APPS.iter().any(|(n, _)| *n == name) {
            return Some(Action::OpenApp { app: name });
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn short_commands_run_without_a_model() {
        let s = |down, amount| Some(Action::Scroll { down, amount });
        assert_eq!(
            instant("scroll down", "notepad.exe"),
            s(true, Amount::Normal)
        );
        assert_eq!(
            instant("Please scroll up a little bit.", ""),
            s(false, Amount::Little)
        );
        assert_eq!(instant("scroll down a page", ""), s(true, Amount::Page));
        assert_eq!(instant("page down", ""), s(true, Amount::Page));
        assert_eq!(
            instant("next tab", "chrome.exe"),
            Some(Action::Key {
                keys: "ctrl+tab".into()
            })
        );
        assert_eq!(instant("go back", "msedge.exe"), Some(Action::Back));
        assert_eq!(
            instant("press enter", "notepad.exe"),
            Some(Action::Key {
                keys: "enter".into()
            })
        );
        assert_eq!(
            instant("hey viola, undo", "notepad.exe"),
            Some(Action::Key {
                keys: "ctrl+z".into()
            })
        );
        assert_eq!(
            instant("open notepad", ""),
            Some(Action::OpenApp {
                app: "notepad".into()
            })
        );
    }

    #[test]
    fn anything_more_goes_to_the_model() {
        assert_eq!(instant("open notepad and type hello", ""), None);
        assert_eq!(instant("go back to the inbox", "chrome.exe"), None);
        assert_eq!(instant("open the report", ""), None);
        assert_eq!(
            instant("press ctrl+alt+del", ""),
            None,
            "keys outside the allowed list"
        );
        assert_eq!(
            instant("new tab", "notepad.exe"),
            None,
            "ctrl+t means something else there"
        );
        assert_eq!(instant("find Jev on this page", "chrome.exe"), None);
    }
}
