//! A task can be stopped at any moment, and it ends by itself when it gets nowhere.
mod common;

use common::{Desk, Model, Person};
use serde_json::{json, Value};
use viola_agent::agent::{run, Options, Outcome};
use viola_agent::screen::Screen;

const GOAL: &str = "write the notes and tidy them";

fn go(desk: &mut Desk, model: &mut Model, person: &mut Person, steps: usize) -> Outcome {
    let opts = Options { max_steps: steps, ..Options::default() };
    run(GOAL, desk, model, person, &opts)
}

#[test]
fn stopped_before_it_begins() {
    let mut person = Person { stops_after: Some(0), ..Person::default() };
    let (mut desk, mut model) = (Desk::new(&["button Bold"]), Model::default());
    assert!(matches!(go(&mut desk, &mut model, &mut person, 5), Outcome::Stopped(_)));
    assert!(model.asked.is_empty());
}

#[test]
fn stopped_in_the_middle_of_a_list() {
    let mut person = Person { stops_after: Some(1), ..Person::default() };
    let mut desk = Desk::new(&["button Bold", "button Italic"]);
    let mut model = Model::says(&[json!({"actions": [{"action": "tap", "n": 1, "name": "Bold"}, {"action": "tap", "n": 2, "name": "Italic"}]})]);
    assert!(matches!(go(&mut desk, &mut model, &mut person, 5), Outcome::Stopped(_)));
    assert_eq!(desk.names(), ["tap 1"]);
}

#[test]
fn it_gives_up_after_its_steps() {
    let says: Vec<Value> = (0..9).map(|_| json!({"action": "wait"})).collect();
    let mut model = Model::says(&says);
    let out = go(&mut Desk::new(&["button Bold"]), &mut model, &mut Person::default(), 4);
    assert!(matches!(out, Outcome::Failed(s) if s.starts_with("Stopped after 4 steps") && s.ends_with("Notes")));
}

#[test]
fn three_broken_replies_end_it() {
    let says: Vec<Value> = (0..5).map(|_| json!({"action": "fly"})).collect();
    let mut model = Model::says(&says);
    let out = go(&mut Desk::new(&[]), &mut model, &mut Person::default(), 9);
    assert!(matches!(out, Outcome::Failed(s) if s.contains("unknown action \"fly\"")));
    assert_eq!(model.asked.len(), 3);
}

#[test]
fn no_answer_from_the_model() {
    let out = go(&mut Desk::new(&[]), &mut Model::fails("429 limit"), &mut Person::default(), 9);
    assert_eq!(out, Outcome::Failed("The model didn't answer: 429 limit".into()));
}

#[test]
fn a_closed_window_is_not_looked_for_elsewhere() {
    let mut desk = Desk::new(&[]);
    desk.now = Screen::closed("notepad.exe");
    let mut model = Model::default();
    assert!(matches!(go(&mut desk, &mut model, &mut Person::default(), 9), Outcome::Failed(s) if s.contains("open it again")));
    assert!(model.asked.is_empty());
}

#[test]
fn a_question_ends_it_or_is_answered() {
    let ask = json!({"action": "ask", "question": "Which note?"});
    let out = go(&mut Desk::new(&[]), &mut Model::says(std::slice::from_ref(&ask)), &mut Person::default(), 9);
    assert_eq!(out, Outcome::NeedsUser("Which note?".into()));

    let mut person = Person { answer: Some("the first".into()), ..Person::default() };
    let mut model = Model::says(&[ask, json!({"action": "done", "summary": "ok"}), json!({"ok": true})]);
    assert_eq!(go(&mut Desk::new(&[]), &mut model, &mut person, 9), Outcome::Done("ok".into()));
    assert!(model.asked[1].contains("the user answered: the first"));
}
