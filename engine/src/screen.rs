//! What the model sees: the window as short numbered text lines, not pixels.
//!
//! ```text
//! Window: Inbox - Gmail (Google Chrome)
//! Other open windows (top first): Notepad: notes.txt | Claude app (frame only)
//! Tabs (3): 1 Inbox [current] · 2 Rust docs · 3 (private tab)
//! Page: https://mail.google.com/mail/u/0/#inbox
//! 1 [button] Compose
//! 2 [field] Search mail = invoices
//! 3 [link] Project update - Tomorrow's meeting
//! ```

use std::collections::HashSet;

/// One element the model can act on, numbered from 1 in reading order.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Element {
    pub n: usize,
    pub role: String,
    pub name: String,
    pub value: String,
}

impl Element {
    pub fn line(&self) -> String {
        let mut s = format!("{} [{}] {}", self.n, self.role, self.name);
        if !self.value.is_empty() {
            s.push_str(" = ");
            s.push_str(&self.value);
        }
        s.trim_end().to_string()
    }
}

/// One reading of the screen.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Screen {
    /// Exe name of the window being worked in (lower case).
    pub app: String,
    /// Its title ("" when the window is sensitive).
    pub title: String,
    /// Lines before the elements: window, other windows, tabs, page URL, or the reason it is hidden.
    pub header: Vec<String>,
    pub elements: Vec<Element>,
    /// True when the list was cut (too many elements or out of time).
    pub truncated: bool,
}

impl Screen {
    /// The full text, as the model would see it before `compact`.
    pub fn text(&self) -> String {
        let mut lines = self.header.clone();
        lines.extend(self.elements.iter().map(Element::line));
        if self.truncated {
            lines.push("(more below: scroll)".into());
        }
        lines.join("\n")
    }

    /// The screen when the window being worked in has closed.
    pub fn closed(app: &str) -> Screen {
        Screen {
            header: vec![format!(
                "Window: (closed) the {app} window you were working in is not open any more"
            )],
            ..Screen::default()
        }
    }

    pub fn target_closed(&self) -> bool {
        self.header
            .first()
            .is_some_and(|h| h.starts_with("Window: (closed)"))
    }

    pub fn has_readable_text(&self) -> bool {
        !self.elements.is_empty()
    }

    pub fn element(&self, n: usize) -> Option<&Element> {
        self.elements.iter().find(|e| e.n == n)
    }

    /// The first line that shows `key` as a whole word anywhere except inside an input field: a saved
    /// record in a list, a status message. Text the agent typed into a field doesn't count, so this
    /// tells "typed it" apart from "saved it".
    pub fn shown_outside_fields(&self, key: &str) -> Option<String> {
        let key = key.trim();
        if key.is_empty() {
            return None;
        }
        self.elements
            .iter()
            .filter(|e| e.role != "field")
            .find(|e| has_word(&e.name, key) || has_word(&e.value, key))
            .map(Element::line)
    }
}

/// `key` in `text` with no letter or digit right before or after it (case ignored).
pub fn has_word(text: &str, key: &str) -> bool {
    let (t, k) = (text.to_lowercase(), key.to_lowercase());
    let mut from = 0;
    while let Some(i) = t[from..].find(&k) {
        let at = from + i;
        let end = at + k.len();
        let before = t[..at].chars().next_back();
        let after = t[end..].chars().next();
        if !before.is_some_and(char::is_alphanumeric) && !after.is_some_and(char::is_alphanumeric) {
            return true;
        }
        from = at + k.len().max(1);
        if from >= t.len() {
            break;
        }
        while !t.is_char_boundary(from) {
            from += 1;
        }
    }
    false
}

/// Fewer tokens per step: no repeated words inside a label ("Steam Steam"), no empty or duplicate lines,
/// labels cut to 70 characters, at most `max_lines` lines / `max_chars` characters.
pub fn compact(screen_text: &str, max_lines: usize, max_chars: usize) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    let mut size = 0usize;
    for ln in screen_text.lines() {
        let (num, rest) = ln.split_once(' ').unwrap_or((ln, ""));
        let (role, label) = if rest.starts_with('[') {
            match rest.split_once(']') {
                Some((r, l)) => (r.to_string(), l.trim_start().to_string()),
                None => (String::new(), rest.to_string()),
            }
        } else {
            (String::new(), rest.to_string())
        };
        let mut words: Vec<&str> = label.split_whitespace().collect();
        let half = words.len() / 2;
        if half > 0 && words[..half] == words[half..2 * half] {
            words.drain(half..2 * half);
        }
        // A document line carries its text (up to 160 characters plus a count); keep it whole. Mark any cut,
        // or a long line reads as text that was only partly typed.
        let max = if role.starts_with("[doc") { 220 } else { 70 };
        let joined = words.join(" ");
        let mut label: String = joined.chars().take(max).collect();
        if joined.chars().count() > max {
            label.push('…');
        }
        let is_element = num.chars().all(|c| c.is_ascii_digit()) && !num.is_empty();
        if is_element {
            // Tabs and anything with a state (current, on/off) are never merged: they carry progress. Input
            // fields aren't either: a form's label and its field share a name, and the field is the one to use.
            let keep_all =
                role.starts_with("[tab") || role.starts_with("[field") || role.contains(' ');
            if (label.is_empty() && role != "[field" && role != "[list")
                || (!label.is_empty() && !keep_all && seen.contains(&label))
            {
                continue;
            }
            seen.insert(label.clone());
        }
        let line = if !is_element {
            ln.to_string()
        } else if role.is_empty() {
            format!("{num} {label}")
        } else {
            format!("{num} {role}] {label}").trim_end().to_string()
        };
        if out.len() >= max_lines || size + line.len() > max_chars {
            out.push("(more below: scroll)".into());
            break;
        }
        size += line.len() + 1;
        out.push(line);
    }
    out.join("\n")
}

/// Collapse whitespace and cut to `max` characters.
pub fn tidy(s: &str, max: usize) -> String {
    s.split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(max)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn el(n: usize, role: &str, name: &str, value: &str) -> Element {
        Element {
            n,
            role: role.into(),
            name: name.into(),
            value: value.into(),
        }
    }

    #[test]
    fn a_field_named_like_its_label_is_kept() {
        let c = compact(
            "1 [text] Customer ID:\n2 [field] Customer ID:\n3 [text] Customer ID:",
            40,
            2000,
        );
        assert!(c.contains("2 [field] Customer ID:"), "{c}");
        assert!(!c.contains("3 [text]"), "plain duplicates still go: {c}");
    }

    #[test]
    fn renders_numbered_lines() {
        let s = Screen {
            app: "notepad.exe".into(),
            title: "a.txt".into(),
            header: vec!["Window: a.txt (Notepad)".into()],
            elements: vec![
                el(1, "button", "Save", ""),
                el(2, "field", "Text editor", "hello"),
            ],
            truncated: true,
        };
        assert_eq!(
            s.text(),
            "Window: a.txt (Notepad)\n1 [button] Save\n2 [field] Text editor = hello\n(more below: scroll)"
        );
        assert_eq!(s.element(2).unwrap().value, "hello");
    }

    #[test]
    fn compact_dedups_and_cuts() {
        let text = "Window: x\n1 [button] Steam Steam\n2 [text] Steam\n3 [field] \n4 [link] Next";
        let c = compact(text, 70, 3000);
        assert_eq!(c, "Window: x\n1 [button] Steam\n3 [field]\n4 [link] Next");
        let many: String = (1..=100).map(|i| format!("{i} [item] row {i}\n")).collect();
        let tabs = "1 [tab] Untitled\n2 [tab current] Untitled\n3 [tab] Untitled";
        assert_eq!(compact(tabs, 70, 3000), tabs);
        let doc = format!(
            "1 [doc] Text editor = {} (60 characters)",
            "abcde ".repeat(10).trim()
        );
        assert_eq!(compact(&doc, 70, 3000), doc, "a document's text isn't cut");
        let long = format!("1 [link] {}", "word ".repeat(30));
        assert!(compact(&long, 70, 3000).ends_with('…'));
        let c = compact(&many, 10, 3000);
        assert_eq!(c.lines().count(), 11);
        assert!(c.ends_with("(more below: scroll)"));
    }

    #[test]
    fn tidy_collapses_whitespace() {
        assert_eq!(tidy("  a \n b\tc  ", 10), "a b c");
        assert_eq!(tidy("abcdef", 3), "abc");
    }
}
