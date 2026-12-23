//! The actions a model may ask for, one per step, as JSON: `{"think": "...", "action": "tap", "n": 7}`.

use serde_json::Value;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    Tap {
        n: usize,
    },
    Type {
        n: usize,
        text: String,
    },
    Key {
        keys: String,
    },
    Scroll {
        down: bool,
        amount: Amount,
    },
    Drag {
        n: usize,
        to: usize,
    },
    Back,
    Wait,
    OpenUrl {
        url: String,
    },
    OpenPath {
        path: String,
    },
    OpenApp {
        app: String,
    },
    Window {
        what: WindowOp,
        app: String,
    },
    Tabs {
        what: TabsOp,
        keep: String,
        matching: String,
    },
    /// Goal met: the facts the user needs.
    Done {
        summary: String,
    },
    /// The model needs the user (a choice only they can make, a sign-in, stuck).
    Ask {
        question: String,
    },
    /// Required instead of tapping anything risky: the user must say yes first.
    Confirm {
        n: usize,
        summary: String,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Amount {
    Little,
    Normal,
    Page,
}

impl Amount {
    /// Wheel notches.
    pub fn notches(self) -> u32 {
        match self {
            Amount::Little => 2,
            Amount::Normal => 4,
            Amount::Page => 8,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WindowOp {
    Minimize,
    Maximize,
    Front,
    ShowDesktop,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TabsOp {
    CloseOthers,
    Close,
    Switch,
}

fn num(v: &Value, key: &str) -> Option<usize> {
    match v.get(key)? {
        Value::Number(n) => n.as_u64().map(|x| x as usize),
        Value::String(s) => s.trim().parse().ok(),
        _ => None,
    }
}

fn text(v: &Value, key: &str) -> String {
    match v.get(key) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => String::new(),
    }
}

fn need_n(v: &Value, key: &str, kind: &str) -> Result<usize, String> {
    num(v, key)
        .filter(|n| *n > 0)
        .ok_or_else(|| format!("{kind} needs \"{key}\": an element number from the screen list"))
}

impl Action {
    /// Parse a model's reply (already JSON). Lenient on numbers given as strings and on a missing
    /// `action` when a `summary` is present (treated as done).
    pub fn from_json(v: &Value) -> Result<Action, String> {
        let kind = text(v, "action").to_ascii_lowercase();
        let kind = if kind.is_empty() && v.get("summary").is_some() {
            "done".to_string()
        } else {
            kind
        };
        Ok(match kind.as_str() {
            "tap" | "click" => Action::Tap {
                n: need_n(v, "n", "tap")?,
            },
            "type" => Action::Type {
                n: need_n(v, "n", "type")?,
                text: text(v, "text"),
            },
            "key" => Action::Key {
                keys: {
                    let k = text(v, "keys");
                    if k.is_empty() {
                        text(v, "text")
                    } else {
                        k
                    }
                },
            },
            "scroll" => Action::Scroll {
                down: !text(v, "dir").eq_ignore_ascii_case("up"),
                amount: match text(v, "amount").to_ascii_lowercase().as_str() {
                    "little" => Amount::Little,
                    "page" => Amount::Page,
                    _ => Amount::Normal,
                },
            },
            "drag" => Action::Drag {
                n: need_n(v, "n", "drag")?,
                to: need_n(v, "to", "drag")?,
            },
            "back" => Action::Back,
            "wait" | "read" => Action::Wait,
            "open_url" => Action::OpenUrl {
                url: text(v, "url"),
            },
            "open_path" => Action::OpenPath {
                path: text(v, "path"),
            },
            "open_app" => Action::OpenApp {
                app: text(v, "app"),
            },
            "window" => Action::Window {
                what: match text(v, "do").to_ascii_lowercase().as_str() {
                    "minimize" => WindowOp::Minimize,
                    "maximize" => WindowOp::Maximize,
                    "restore" | "front" | "show" | "focus" | "switch" => WindowOp::Front,
                    "show_desktop" | "desktop" | "minimize_all" => WindowOp::ShowDesktop,
                    other => {
                        return Err(format!(
                            "window: do must be minimize, maximize, front or show_desktop (got \"{other}\")"
                        ))
                    }
                },
                app: text(v, "app"),
            },
            "tabs" => Action::Tabs {
                what: match text(v, "do").to_ascii_lowercase().as_str() {
                    "close_others" => TabsOp::CloseOthers,
                    "close" => TabsOp::Close,
                    "switch" => TabsOp::Switch,
                    other => {
                        return Err(format!(
                            "tabs: do must be close_others, close or switch (got \"{other}\")"
                        ))
                    }
                },
                keep: text(v, "keep"),
                matching: text(v, "match"),
            },
            "done" => Action::Done {
                summary: text(v, "summary"),
            },
            "ask" => Action::Ask {
                question: text(v, "question"),
            },
            "confirm" | "confirm_order" => Action::Confirm {
                n: need_n(v, "n", "confirm")?,
                summary: text(v, "summary"),
            },
            "" => return Err("no \"action\" in the reply".into()),
            other => return Err(format!("unknown action \"{other}\"")),
        })
    }

    /// Short description for the step log the model sees ("tap 7", "type 3 hello").
    pub fn describe(&self) -> String {
        match self {
            Action::Tap { n } => format!("tap {n}"),
            Action::Type { n, text } => format!("type {n} {text}"),
            Action::Key { keys } => format!("key {keys}"),
            Action::Scroll { down, amount } => {
                format!("scroll {} {:?}", if *down { "down" } else { "up" }, amount).to_lowercase()
            }
            Action::Drag { n, to } => format!("drag {n} to {to}"),
            Action::Back => "back".into(),
            Action::Wait => "wait".into(),
            Action::OpenUrl { url } => format!("open_url {url}"),
            Action::OpenPath { path } => format!("open_path {path}"),
            Action::OpenApp { app } => format!("open_app {app}"),
            Action::Window { what, app } => format!("window {what:?} {app}").to_lowercase(),
            Action::Tabs {
                what,
                keep,
                matching,
            } => format!("tabs {what:?} {keep}{matching}").to_lowercase(),
            Action::Done { .. } => "done".into(),
            Action::Ask { .. } => "ask".into(),
            Action::Confirm { n, .. } => format!("confirm {n}"),
        }
        .trim()
        .to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_common_actions() {
        assert_eq!(
            Action::from_json(&json!({"action":"tap","n":7})).unwrap(),
            Action::Tap { n: 7 }
        );
        assert_eq!(
            Action::from_json(&json!({"action":"type","n":"3","text":"hi"})).unwrap(),
            Action::Type {
                n: 3,
                text: "hi".into()
            }
        );
        assert_eq!(
            Action::from_json(&json!({"action":"scroll","dir":"up","amount":"page"})).unwrap(),
            Action::Scroll {
                down: false,
                amount: Amount::Page
            }
        );
        assert_eq!(
            Action::from_json(&json!({"summary":"found it"})).unwrap(),
            Action::Done {
                summary: "found it".into()
            }
        );
        assert_eq!(
            Action::from_json(&json!({"action":"window","do":"switch","app":"chrome"})).unwrap(),
            Action::Window {
                what: WindowOp::Front,
                app: "chrome".into()
            }
        );
    }

    #[test]
    fn rejects_bad_actions() {
        assert!(Action::from_json(&json!({"action":"tap"})).is_err());
        assert!(Action::from_json(&json!({"action":"tap","n":0})).is_err());
        assert!(Action::from_json(&json!({"action":"format_disk"})).is_err());
        assert!(Action::from_json(&json!({"action":"window","do":"close"})).is_err());
        assert!(Action::from_json(&json!({})).is_err());
    }
}
