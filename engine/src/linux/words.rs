//! The instructions for the model speak of a Windows PC. On Linux the few phrases that aren't true are exchanged on
//! the way to the model, so there is one set of instructions to keep up to date.

use serde_json::Value;

use crate::agent::Planner;

const CHANGES: &[(&str, &str)] = &[
    ("a Windows PC", "a Linux PC"),
    ("\"C:\\\\Users\\\\...\"", "\"/home/...\""),
    ("in a [doc] such as Notepad", "in a [doc] such as a text editor"),
];

/// A prompt in Linux words.
pub fn linux(prompt: &str) -> String {
    CHANGES.iter().fold(prompt.to_string(), |p, (from, to)| p.replace(from, to))
}

/// A planner that is told about Linux.
pub struct OnLinux<P: Planner>(pub P);

impl<P: Planner> Planner for OnLinux<P> {
    fn decide(&mut self, system: &str, user: &str) -> Result<Value, String> {
        self.0.decide(&linux(system), user)
    }
    fn usage(&self) -> (u64, u64) {
        self.0.usage()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::agent::{SYSTEM_PROMPT, VERIFY_PROMPT};
    use crate::long::MANAGER_PROMPT;

    #[test]
    fn every_phrase_is_still_there_to_change() {
        for (from, _) in CHANGES {
            assert!(SYSTEM_PROMPT.contains(from), "{from}");
        }
        for p in [SYSTEM_PROMPT, VERIFY_PROMPT, MANAGER_PROMPT] {
            let p = linux(p);
            assert!(!p.contains("Windows PC") && !p.contains("C:\\"), "{p}");
            assert!(p.contains("Linux PC"));
        }
        assert!(linux(SYSTEM_PROMPT).contains("\"path\":\"/home/...\""));
    }

    #[test]
    fn only_the_instructions_change() {
        struct Echo;
        impl Planner for Echo {
            fn decide(&mut self, system: &str, user: &str) -> Result<Value, String> {
                Ok(serde_json::json!([system, user]))
            }
        }
        let v = OnLinux(Echo).decide("on a Windows PC", "write \"a Windows PC\"").unwrap();
        assert_eq!(v[0], "on a Linux PC");
        assert_eq!(v[1], "write \"a Windows PC\"");
    }
}
