//! Typing: into the right field, checked while it happens, going on where it was interrupted.
use super::*;

/// What's left to type into a document that may already end with the start of `text` (an earlier try that
/// was stopped part way). Only a start of 8 or more characters counts, so short coincidences don't.
pub(super) fn still_to_type<'a>(have: &str, text: &'a str) -> &'a str {
    let have = have.trim_end_matches(['\r', '\n']);
    let ends: Vec<usize> = text
        .char_indices()
        .map(|(i, _)| i)
        .skip(1)
        .chain([text.len()])
        .collect();
    for &end in ends.iter().rev() {
        let start = &text[..end];
        if start.chars().count() >= 8.min(text.chars().count()) && have.ends_with(start) {
            return &text[end..];
        }
    }
    text
}

/// Longest text typed in one action (about 15 s at 15 ms a character).
pub const MAX_TYPE_CHARS: usize = 1000;

impl WinDesktop {
    pub(super) fn type_into(&self, n: usize, text: &str) -> Result<(), String> {
        let node = self.node(n)?;
        gates::check_type(&node.name, node.password)?;
        gates::check_line(&win::exe_of(self.target), text)?;
        if !matches!(
            node.kind,
            ControlType::Edit | ControlType::Document | ControlType::ComboBox
        ) {
            return Err(format!(
                "Refused: element {n} (\"{}\") isn't a text field; type only into [field] or [doc] elements.",
                node.name
            ));
        }
        let el = &node.element;
        let document = node.kind == ControlType::Document;
        let own_cursor = self.takeover && self.cursor.is_some();
        if own_cursor {
            self.take_input()?;
            self.show_at(el, true);
            if let Some(c) = &self.cursor {
                c.event(
                    crate::vee::Mood::Working,
                    crate::overlay::ActionCue::Typing,
                    &format!("Typing into {}", tidy(&node.name, 34)),
                );
            }
        }
        if (!self.takeover || own_cursor) && !document {
            if let Ok(p) = el.get_pattern::<UIValuePattern>() {
                if !p.is_readonly().unwrap_or(true) && p.set_value(text).is_ok() {
                    return Ok(());
                }
            }
        }
        self.take_input()?;
        if own_cursor {
            // Put the keyboard focus in the field without the mouse; a real click (mouse put back) if that fails.
            if el.set_focus().is_err() {
                self.real_click(el)?;
            }
        } else {
            self.click(el)?;
        }
        std::thread::sleep(Duration::from_millis(150));
        // Type only if the keyboard focus really is in that field, in that window.
        let focused_ok = self.auto.get_focused_element().ok().is_some_and(|f| {
            self.auto.compare_elements(&f, el).unwrap_or(false)
                || (f.get_process_id().ok() == el.get_process_id().ok()
                    && matches!(
                        f.get_control_type(),
                        Ok(ControlType::Edit | ControlType::Document | ControlType::ComboBox)
                    ))
        });
        if !focused_ok || win::foreground() != self.target {
            let fg = win::foreground();
            let focus = self
                .auto
                .get_focused_element()
                .ok()
                .map(|f| {
                    format!(
                        "{:?} \"{}\"",
                        f.get_control_type().ok(),
                        f.get_name().unwrap_or_default()
                    )
                })
                .unwrap_or_default();
            return Err(format!(
                "Couldn't put the keyboard focus in that field, so nothing was typed (in front: {} \"{}\"; focus: {focus}).",
                win::app_name(fg),
                tidy(&win::title_of(fg), 40)
            ));
        }
        // A one-line field: replace what's there (same result as the Value pattern path). A document
        // (Notepad, Word): add at the end, never wipe what the user already wrote.
        Keyboard::new()
            .send_keys(if document { "{Ctrl}{End}" } else { "{Ctrl}a" })
            .map_err(|e| format!("couldn't place the cursor: {e}"))?;
        if document {
            // Typing that was stopped part way (the user clicked) and is asked for again goes on from where
            // it stopped, and text already at the end isn't typed twice.
            let have = el
                .get_pattern::<UITextPattern>()
                .and_then(|p| p.get_document_range())
                .and_then(|r| r.get_text(-1))
                .unwrap_or_default();
            let rest = still_to_type(&have, text);
            if rest.is_empty() {
                return Ok(());
            }
            return self.type_paced(rest);
        }
        self.type_paced(text)
    }

    /// One character at a time, 15 ms apart (bursts drop or repeat characters in Windows 11 Notepad), and
    /// stop at once if the user presses a key, clicks or scrolls, or another window comes in front.
    pub(super) fn type_paced(&self, text: &str) -> Result<(), String> {
        let total = text.chars().count();
        if total > MAX_TYPE_CHARS {
            return Err(format!(
                "Refused: {total} characters is too long to type at once (max {MAX_TYPE_CHARS}); split it."
            ));
        }
        let started = std::time::Instant::now();
        for (i, c) in text.chars().enumerate() {
            if i > 0 {
                std::thread::sleep(Duration::from_millis(15));
                if crate::hooks::user_input_since(started) {
                    return Err(format!(
                        "Paused: the user pressed a key or clicked, so typing stopped after {i} of {total} characters."
                    ));
                }
                if win::foreground() != self.target {
                    return Err(format!(
                        "Typing stopped after {i} of {total} characters: another window came in front."
                    ));
                }
            }
            Keyboard::new()
                .send_text(&c.to_string())
                .map_err(|e| format!("typing failed after {i} of {total} characters: {e}"))?;
        }
        Ok(())
    }

    pub(super) fn key(&self, keys: &str) -> Result<(), String> {
        let seq = gates::key_sequence(keys)?;
        self.take_input()?;
        Keyboard::new()
            .send_keys(seq)
            .map_err(|e| format!("key failed: {e}"))
    }
}

#[cfg(test)]
mod typing_tests {
    use super::still_to_type;

    #[test]
    fn typing_goes_on_from_where_it_stopped() {
        let t = "Viola typed this with her own cursor.";
        assert_eq!(still_to_type("", t), t);
        assert_eq!(
            still_to_type("Notes\r\nViola typed this with her own cur", t),
            "sor."
        );
        assert_eq!(
            still_to_type("Viola typed this with her own cursor.\r\n", t),
            ""
        );
        assert_eq!(
            still_to_type("Hello Vio", t),
            t,
            "a short coincidence doesn't count"
        );
        assert_eq!(still_to_type("ok", "ok"), "");
    }
}
