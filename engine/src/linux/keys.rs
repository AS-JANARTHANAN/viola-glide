//! Keys on X11: the allowed key names as keysyms, characters as keysyms, and how to press them on the keyboard
//! layout that is in use (which key, with or without Shift). Pure: the layout is handed in.

pub const ESCAPE: u32 = 0xff1b;
pub const SHIFT: u32 = 0xffe1;
pub const CONTROL: u32 = 0xffe3;
pub const ALT: u32 = 0xffe9;
pub const SUPER: u32 = 0xffeb;

/// The keysyms for an allowed key name (`gates::KEYS`), modifiers first. Anything else is refused by the gate.
pub fn chord(keys: &str) -> Result<Vec<u32>, String> {
    crate::gates::key_sequence(keys)?;
    let wanted: String = keys.to_ascii_lowercase().chars().filter(|c| !c.is_whitespace()).collect();
    wanted
        .split('+')
        .map(|k| match k {
            "ctrl" => Ok(CONTROL),
            "alt" => Ok(ALT),
            "enter" => Ok(0xff0d),
            "tab" => Ok(0xff09),
            "escape" => Ok(ESCAPE),
            "backspace" => Ok(0xff08),
            "home" => Ok(0xff50),
            "left" => Ok(0xff51),
            "up" => Ok(0xff52),
            "right" => Ok(0xff53),
            "down" => Ok(0xff54),
            "pageup" => Ok(0xff55),
            "pagedown" => Ok(0xff56),
            "end" => Ok(0xff57),
            "f5" => Ok(0xffc2),
            one if one.len() == 1 => Ok(one.as_bytes()[0] as u32),
            other => Err(format!("Refused: the key \"{other}\" isn't known on Linux.")),
        })
        .collect()
}

/// A character's keysym: Latin letters are themselves, everything else is Unicode's own range. None for control
/// characters, which are never typed.
pub fn keysym(c: char) -> Option<u32> {
    match c {
        '\n' => Some(0xff0d),
        '\t' => Some(0xff09),
        c if c.is_control() => None,
        c if (c as u32) < 0x100 => Some(c as u32),
        c => Some(0x0100_0000 + c as u32),
    }
}

/// The keyboard layout as X reports it: `per` keysyms for each keycode from `min` up.
#[derive(Debug, Clone, Default)]
pub struct Layout {
    pub min: u8,
    pub per: usize,
    pub syms: Vec<u32>,
    /// The layout in use when several are installed (0 is the first).
    pub group: usize,
}

/// How to press one keysym.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Stroke {
    pub code: u8,
    pub shift: bool,
}

fn is_letter(sym: u32) -> bool {
    char::from_u32(if sym >= 0x0100_0000 { sym - 0x0100_0000 } else { sym })
        .is_some_and(|c| c.is_lowercase() || c.is_uppercase())
}

impl Layout {
    fn rows(&self) -> impl Iterator<Item = (u8, &[u32])> {
        self.syms
            .chunks(self.per.max(1))
            .enumerate()
            .filter_map(|(i, r)| Some((u8::try_from(self.min as usize + i).ok()?, r)))
    }

    /// The key that gives `sym` in the layout in use, or None (then a spare key has to be borrowed).
    /// `caps`: Caps Lock is on, which turns Shift round for letters.
    pub fn stroke(&self, sym: u32, caps: bool) -> Option<Stroke> {
        let column = self.group * 2;
        let at = |row: &[u32], i: usize| row.get(column + i).copied().unwrap_or(0);
        for shift in [false, true] {
            for (code, row) in self.rows() {
                let hit = at(row, shift as usize) == sym;
                // A letter key may list only its small letter; X then makes the capital with Shift.
                let capital = shift
                    && at(row, 1) == 0
                    && sym < 0x100
                    && is_letter(sym)
                    && at(row, 0) == (sym as u8 as char).to_ascii_lowercase() as u32
                    && at(row, 0) != sym;
                if hit || capital {
                    return Some(Stroke { code, shift: shift ^ (caps && is_letter(sym)) });
                }
            }
        }
        None
    }

    /// The keycodes with this keysym in any place (all the Esc keys, all the modifiers).
    pub fn codes(&self, sym: u32) -> Vec<u8> {
        self.rows().filter(|(_, r)| r.contains(&sym)).map(|(c, _)| c).collect()
    }

    /// Keys with nothing on them, to borrow for characters the layout doesn't have; the last ones first.
    pub fn spares(&self) -> Vec<u8> {
        let mut free: Vec<u8> = self.rows().filter(|(_, r)| r.iter().all(|s| *s == 0)).map(|(c, _)| c).collect();
        free.reverse();
        free
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn layout(group: usize) -> Layout {
        // 10: a A | Cyrillic ef EF;  11: 1 ! | 1 !;  12: nothing;  13: Escape;  14: only a small b
        Layout {
            min: 10,
            per: 4,
            syms: vec![
                0x61, 0x41, 0x6c6, 0x6e6, 0x31, 0x21, 0x31, 0x21, 0, 0, 0, 0, ESCAPE, 0, ESCAPE, 0, 0x62, 0, 0, 0,
            ],
            group,
        }
    }

    #[test]
    fn every_allowed_key_has_a_keysym() {
        for (name, _) in crate::gates::KEYS {
            assert!(chord(name).is_ok(), "{name}");
        }
        assert_eq!(chord("ctrl+l").unwrap(), [CONTROL, 'l' as u32]);
        assert_eq!(chord("Ctrl + Tab").unwrap(), [CONTROL, 0xff09]);
        for bad in ["super+r", "alt+f2", "ctrl+alt+t", "alt+f4", ""] {
            assert!(chord(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn characters_as_keysyms() {
        assert_eq!(keysym('a'), Some(0x61));
        assert_eq!(keysym('é'), Some(0xe9));
        assert_eq!(keysym('வ'), Some(0x0100_0bb5));
        assert_eq!(keysym('\n'), Some(0xff0d));
        assert_eq!(keysym('\u{1b}'), None, "typed text can't press Esc");
    }

    #[test]
    fn strokes_follow_the_layout_in_use() {
        let l = layout(0);
        assert_eq!(l.stroke(0x61, false), Some(Stroke { code: 10, shift: false }));
        assert_eq!(l.stroke(0x41, false), Some(Stroke { code: 10, shift: true }));
        assert_eq!(l.stroke(0x41, true), Some(Stroke { code: 10, shift: false }), "Caps Lock is on");
        assert_eq!(l.stroke(0x61, true), Some(Stroke { code: 10, shift: true }));
        assert_eq!(l.stroke(0x21, true), Some(Stroke { code: 11, shift: true }), "not for signs");
        assert_eq!(l.stroke(0x42, false), Some(Stroke { code: 14, shift: true }));
        assert_eq!(l.stroke(0x7a, false), None);
        assert_eq!(layout(1).stroke(0x61, false), None, "the second layout has no a");
        assert_eq!(layout(1).stroke(0x31, false), Some(Stroke { code: 11, shift: false }));
    }

    #[test]
    fn spare_and_escape_keys() {
        assert_eq!(layout(0).spares(), [12]);
        assert_eq!(layout(0).codes(ESCAPE), [13]);
        assert!(Layout::default().spares().is_empty());
    }
}
