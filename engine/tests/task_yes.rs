//! Sending, deleting and buying wait for the person's yes, and the yes counts for that one button only.
mod common;

use common::{Desk, Model, Person};
use serde_json::{json, Value};
use viola_agent::agent::{run, Options, Outcome};
use viola_agent::screen::Screen;

fn go(desk: &mut Desk, says: &[Value], person: &mut Person) -> (Outcome, Model) {
    let mut model = Model::says(says);
    let out = run("mail the notes to Asha", desk, &mut model, person, &Options::default());
    (out, model)
}

fn send() -> Value {
    json!({"action": "confirm", "n": 1, "name": "Send", "summary": "mail to Asha"})
}

#[test]
fn nothing_is_sent_without_asking() {
    let mut desk = Desk::new(&["button Send"]);
    let (_, model) = go(&mut desk, &[json!({"action": "tap", "n": 1})], &mut Person::default());
    assert!(desk.did.is_empty());
    assert!(model.asked[1].contains("needs the user's yes first"));
}

#[test]
fn after_a_yes_it_is_pressed_once() {
    let mut desk = Desk::new(&["button Send"]);
    let mut person = Person { yes: true, ..Person::default() };
    let (out, _) = go(&mut desk, &[send(), json!({"action": "done", "summary": "sent"}), json!({"ok": true})], &mut person);
    assert_eq!(out, Outcome::Done("sent".into()));
    assert_eq!(desk.did.len(), 1);
    assert!(desk.did[0].1, "pressed as approved");
    assert_eq!(person.was_asked, ["Send: mail to Asha"]);
}

#[test]
fn after_a_no_nothing_happens() {
    let mut desk = Desk::new(&["button Send"]);
    let (out, _) = go(&mut desk, &[send()], &mut Person::default());
    assert!(matches!(out, Outcome::Done(s) if s.starts_with("Not done: you said no")));
    assert!(desk.did.is_empty());
}

/// A person who takes so long to answer that the window changes meanwhile.
struct Slow(std::rc::Rc<std::cell::Cell<bool>>);

impl viola_agent::agent::User for Slow {
    fn confirm(&mut self, _: &str, _: &str, _: &str) -> bool {
        self.0.set(true);
        true
    }
    fn answer(&mut self, _: &str) -> Option<String> {
        None
    }
    fn progress(&mut self, _: usize, _: &str) {}
    fn stopped(&self) -> bool {
        false
    }
}

struct Changing(Desk, std::rc::Rc<std::cell::Cell<bool>>, Screen);

impl viola_agent::agent::Desktop for Changing {
    fn read(&mut self) -> Screen {
        if self.1.get() { self.2.clone() } else { self.0.read() }
    }
    fn perform(&mut self, a: &viola_agent::action::Action, yes: bool) -> Result<(), String> {
        self.0.perform(a, yes)
    }
}

#[test]
fn a_yes_does_not_count_for_a_changed_window() {
    let two = common::screen(&["button Send", "button Send"]);
    let other = Screen { title: "Another mail".into(), ..common::screen(&["button Send"]) };
    for after in [two, other, common::screen(&["button Close"])] {
        let said = std::rc::Rc::new(std::cell::Cell::new(false));
        let mut desk = Changing(Desk::new(&["button Send"]), said.clone(), after);
        let out = run("mail the notes to Asha", &mut desk, &mut Model::says(&[send()]), &mut Slow(said), &Options::default());
        assert!(matches!(out, Outcome::Failed(s) if s.contains("Nothing was pressed")));
        assert!(desk.0.did.is_empty());
    }
}

#[test]
fn a_payment_is_refused_even_after_a_yes() {
    let mut desk = Desk::new(&["button Pay now"]);
    let mut person = Person { yes: true, ..Person::default() };
    let (out, _) = go(&mut desk, &[json!({"action": "confirm", "n": 1, "summary": "pay"})], &mut person);
    assert!(matches!(out, Outcome::Failed(s) if s.contains("payment")));
    assert!(desk.did.is_empty());
}
