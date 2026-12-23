//! A made-up computer, a model that says what it was told to, and a person: enough to run whole tasks without a screen, a key or a wait.
#![allow(dead_code)] // each test file uses its own part of this

use std::collections::VecDeque;

use serde_json::Value;
use viola_agent::action::Action;
use viola_agent::agent::{Desktop, Planner, User};
use viola_agent::gates;
use viola_agent::screen::{Element, Screen};

/// A window of Notepad with these elements: "button Save", "field Name = Asha".
pub fn screen(items: &[&str]) -> Screen {
    let elements = items
        .iter()
        .enumerate()
        .map(|(i, item)| {
            let (role, rest) = item.split_once(' ').unwrap_or((item, ""));
            let (name, value) = rest.split_once(" = ").unwrap_or((rest, ""));
            Element {
                n: i + 1,
                role: role.into(),
                name: name.into(),
                value: value.into(),
            }
        })
        .collect();
    Screen {
        app: "notepad.exe".into(),
        title: "Notes".into(),
        header: vec!["Window: Notes (Notepad)".into()],
        elements,
        truncated: false,
    }
}

type Reaction = Box<dyn FnMut(&Action, &mut Screen)>;

/// The made-up computer. It keeps the real rule for buttons, so a refused press is refused here too.
pub struct Desk {
    pub now: Screen,
    pub did: Vec<(Action, bool)>,
    react: Reaction,
}

impl Desk {
    pub fn new(items: &[&str]) -> Desk {
        Desk::with(items, |_, _| {})
    }

    /// `react` changes the screen after an action, as an app would.
    pub fn with(items: &[&str], react: impl FnMut(&Action, &mut Screen) + 'static) -> Desk {
        Desk {
            now: screen(items),
            did: Vec::new(),
            react: Box::new(react),
        }
    }

    pub fn names(&self) -> Vec<String> {
        self.did.iter().map(|(a, _)| a.describe()).collect()
    }
}

impl Desktop for Desk {
    fn read(&mut self) -> Screen {
        self.now.clone()
    }

    fn perform(&mut self, action: &Action, approved: bool) -> Result<(), String> {
        if let Action::Tap { n } = action {
            let el = self.now.element(*n).ok_or(format!("No element {n}."))?;
            gates::check_tap(&el.name, approved)?;
        }
        self.did.push((action.clone(), approved));
        (self.react)(action, &mut self.now);
        Ok(())
    }
}

/// Says these replies in order, then no more. Keeps what it was asked.
#[derive(Default)]
pub struct Model {
    replies: VecDeque<Result<Value, String>>,
    pub asked: Vec<String>,
}

impl Model {
    pub fn says(replies: &[Value]) -> Model {
        Model {
            replies: replies.iter().cloned().map(Ok).collect(),
            asked: Vec::new(),
        }
    }

    pub fn fails(why: &str) -> Model {
        Model {
            replies: VecDeque::from([Err(why.to_string())]),
            asked: Vec::new(),
        }
    }
}

impl Planner for Model {
    fn decide(&mut self, _system: &str, user: &str) -> Result<Value, String> {
        self.asked.push(user.to_string());
        self.replies
            .pop_front()
            .unwrap_or_else(|| Err("nothing left to say".into()))
    }

    fn usage(&self) -> (u64, u64) {
        (self.asked.len() as u64, 0)
    }
}

/// The person at the made-up computer.
#[derive(Default)]
pub struct Person {
    pub yes: bool,
    pub answer: Option<String>,
    /// Stops the task once this many steps were shown.
    pub stops_after: Option<usize>,
    pub was_asked: Vec<String>,
    pub saw: Vec<String>,
}

impl User for Person {
    fn confirm(&mut self, summary: &str, element: &str, _app: &str) -> bool {
        self.was_asked.push(format!("{element}: {summary}"));
        self.yes
    }

    fn answer(&mut self, question: &str) -> Option<String> {
        self.was_asked.push(question.to_string());
        self.answer.clone()
    }

    fn progress(&mut self, _step: usize, text: &str) {
        self.saw.push(text.to_string());
    }

    fn stopped(&self) -> bool {
        self.stops_after.is_some_and(|n| self.saw.len() >= n)
    }
}
