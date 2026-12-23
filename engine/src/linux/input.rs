//! What to press, planned before anything is sent. A plan always lets go of what it holds.

use super::keys::{self, Layout};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Op {
    Key { code: u8, down: bool },
    Button { button: u8, down: bool },
    Move { x: i32, y: i32 },
    Wait(u64),
    /// Put a character on a key that has none; the sender takes it off again when it is done.
    Borrow { code: u8, sym: u32 },
}

pub const LEFT: u8 = 1;
const WHEEL_UP: u8 = 4;
const WHEEL_DOWN: u8 = 5;

fn key(code: u8) -> [Op; 2] {
    [Op::Key { code, down: true }, Op::Key { code, down: false }]
}

fn code_of(layout: &Layout, sym: u32) -> Result<u8, String> {
    layout
        .stroke(sym, false)
        .or_else(|| Layout { group: 0, ..layout.clone() }.stroke(sym, false))
        .map(|s| s.code)
        .or_else(|| layout.codes(sym).first().copied())
        .ok_or_else(|| "This keyboard layout doesn't have that key.".to_string())
}

/// An allowed key or shortcut: modifiers down, the key, modifiers up again.
pub fn chord(layout: &Layout, name: &str) -> Result<Vec<Op>, String> {
    let codes: Vec<u8> = keys::chord(name)?.into_iter().map(|s| code_of(layout, s)).collect::<Result<_, _>>()?;
    let mut ops: Vec<Op> = codes.iter().map(|&code| Op::Key { code, down: true }).collect();
    ops.extend(codes.iter().rev().map(|&code| Op::Key { code, down: false }));
    Ok(ops)
}

/// One character of a text. `nth` counts the borrowed ones, so neighbours don't share a key: an app looks a key up
/// a moment after it is pressed.
pub fn character(layout: &Layout, c: char, caps: bool, nth: &mut usize) -> Result<Vec<Op>, String> {
    let sym = keys::keysym(c).ok_or("Refused: the text has a control character in it.")?;
    if let Some(s) = layout.stroke(sym, caps) {
        let mut ops = Vec::new();
        if s.shift {
            let code = code_of(layout, keys::SHIFT)?;
            ops.push(Op::Key { code, down: true });
            ops.extend(key(s.code));
            ops.push(Op::Key { code, down: false });
        } else {
            ops.extend(key(s.code));
        }
        return Ok(ops);
    }
    let spares = layout.spares();
    if spares.is_empty() {
        return Err(format!("This keyboard layout has no room to type \"{c}\"."));
    }
    let code = spares[*nth % spares.len()];
    *nth += 1;
    let mut ops = vec![Op::Borrow { code, sym }, Op::Wait(40)];
    ops.extend(key(code));
    ops.push(Op::Wait(40));
    Ok(ops)
}

pub fn click() -> Vec<Op> {
    vec![Op::Button { button: LEFT, down: true }, Op::Wait(30), Op::Button { button: LEFT, down: false }]
}

/// Wheel notches with a short pause between them.
pub fn wheel(down: bool, notches: u32) -> Vec<Op> {
    let button = if down { WHEEL_DOWN } else { WHEEL_UP };
    (0..notches)
        .flat_map(|_| [Op::Button { button, down: true }, Op::Button { button, down: false }, Op::Wait(60)])
        .collect()
}

/// Press at `a`, move to `b` in small steps, let go.
pub fn drag(a: (i32, i32), b: (i32, i32)) -> Vec<Op> {
    const STEPS: i32 = 20;
    let mut ops = vec![Op::Move { x: a.0, y: a.1 }, Op::Button { button: LEFT, down: true }, Op::Wait(80)];
    for i in 1..=STEPS {
        ops.push(Op::Move { x: a.0 + (b.0 - a.0) * i / STEPS, y: a.1 + (b.1 - a.1) * i / STEPS });
        ops.push(Op::Wait(15));
    }
    ops.extend([Op::Wait(80), Op::Button { button: LEFT, down: false }]);
    ops
}

/// What has to be let go of after the first `sent` steps of a plan, the last pressed first.
pub fn held(ops: &[Op], sent: usize) -> Vec<Op> {
    let mut down: Vec<Op> = Vec::new();
    for op in ops.iter().take(sent) {
        match *op {
            Op::Key { down: true, .. } | Op::Button { down: true, .. } => down.push(*op),
            Op::Key { code, .. } => down.retain(|d| *d != Op::Key { code, down: true }),
            Op::Button { button, .. } => down.retain(|d| *d != Op::Button { button, down: true }),
            _ => {}
        }
    }
    down.into_iter()
        .rev()
        .map(|op| match op {
            Op::Key { code, .. } => Op::Key { code, down: false },
            Op::Button { button, .. } => Op::Button { button, down: false },
            other => other,
        })
        .collect()
}

#[cfg(test)]
pub mod tests {
    use super::*;

    /// a, b and 1 with Shift, Control, Alt, Enter, Tab, Escape, End, and two free keys.
    pub fn layout() -> Layout {
        let rows: &[[u32; 2]] = &[
            [0x61, 0x41], [0x62, 0x42], [0x31, 0x21], [keys::SHIFT, 0], [keys::CONTROL, 0], [keys::ALT, 0],
            [0xff0d, 0], [0xff09, 0], [keys::ESCAPE, 0], [0xff57, 0], [0, 0], [0, 0], [0xff51, 0],
        ];
        Layout { min: 10, per: 2, syms: rows.concat(), group: 0 }
    }

    fn lets_go(ops: &[Op]) {
        assert!(held(ops, ops.len()).is_empty(), "{ops:?}");
    }

    #[test]
    fn shortcuts_hold_and_release_in_order() {
        let ops = chord(&layout(), "ctrl+a").unwrap();
        assert_eq!(
            ops,
            [
                Op::Key { code: 14, down: true },
                Op::Key { code: 10, down: true },
                Op::Key { code: 10, down: false },
                Op::Key { code: 14, down: false },
            ]
        );
        assert_eq!(chord(&layout(), "alt+left").unwrap().len(), 4);
        assert!(chord(&layout(), "alt+f4").is_err());
        assert!(chord(&layout(), "f5").is_err(), "not on this keyboard");
        lets_go(&ops);
        assert_eq!(held(&ops, 2), [Op::Key { code: 10, down: false }, Op::Key { code: 14, down: false }]);
    }

    #[test]
    fn a_shortcut_works_on_a_layout_without_latin_letters() {
        let l = Layout { min: 10, per: 4, syms: vec![0x61, 0x41, 0x6c6, 0x6e6, keys::CONTROL, 0, keys::CONTROL, 0], group: 1 };
        assert_eq!(chord(&l, "ctrl+a").unwrap()[1], Op::Key { code: 10, down: true });
    }

    #[test]
    fn characters_with_shift_and_borrowed_keys() {
        let mut nth = 0;
        assert_eq!(character(&layout(), 'a', false, &mut nth).unwrap().len(), 2);
        let big = character(&layout(), 'A', false, &mut nth).unwrap();
        assert_eq!(big[0], Op::Key { code: 13, down: true });
        lets_go(&big);
        let one = character(&layout(), 'வ', false, &mut nth).unwrap();
        let two = character(&layout(), 'ண', false, &mut nth).unwrap();
        assert_ne!(one[2], two[2], "neighbours use different keys");
        assert_eq!(nth, 2);
        lets_go(&one);
        assert!(character(&layout(), '\u{1b}', false, &mut nth).is_err());
        assert!(character(&Layout::default(), 'a', false, &mut nth).is_err());
    }

    #[test]
    fn mouse_plans_let_go() {
        for ops in [click(), wheel(true, 3), wheel(false, 1), drag((0, 0), (100, 50))] {
            lets_go(&ops);
        }
        assert!(wheel(true, 1).contains(&Op::Button { button: 5, down: true }));
        assert!(drag((0, 0), (100, 50)).contains(&Op::Move { x: 100, y: 50 }));
        assert_eq!(held(&drag((0, 0), (9, 9)), 5), [Op::Button { button: LEFT, down: false }]);
    }
}
