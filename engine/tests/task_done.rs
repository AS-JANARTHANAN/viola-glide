//! A task ends as done only when the screen shows it.
mod common;

use common::{Desk, Model, Person};
use serde_json::json;
use viola_agent::agent::{run, Options, Outcome};

fn go(goal: &str, desk: &mut Desk, model: &mut Model) -> Outcome {
    run(goal, desk, model, &mut Person::default(), &Options::default())
}

#[test]
fn done_is_checked_by_a_second_look() {
    let mut desk = Desk::new(&["button Bold"]);
    let mut model = Model::says(&[
        json!({"action": "tap", "n": 1}),
        json!({"action": "done", "summary": "It is bold."}),
        json!({"ok": true}),
    ]);
    assert_eq!(go("make the title bold", &mut desk, &mut model), Outcome::Done("It is bold.".into()));
    assert_eq!(desk.names(), ["tap 1"]);
    assert!(model.asked[2].contains("The agent's summary: It is bold."));
}

#[test]
fn a_false_done_goes_back_to_work() {
    let mut desk = Desk::new(&["button Bold"]);
    let mut model = Model::says(&[
        json!({"action": "done", "summary": "ready"}),
        json!({"ok": false, "why": "the title is still thin"}),
        json!({"action": "tap", "n": 1}),
        json!({"action": "done", "summary": "now it is"}),
        json!({"ok": true}),
    ]);
    assert_eq!(go("make the title bold", &mut desk, &mut model), Outcome::Done("now it is".into()));
    assert!(model.asked[2].contains("NOT DONE") && model.asked[2].contains("the title is still thin"));
}

#[test]
fn the_check_itself_may_fail() {
    let mut model = Model::says(&[json!({"action": "done"})]);
    assert_eq!(go("make the title bold", &mut Desk::new(&[]), &mut model), Outcome::Done("Done.".into()));
}

#[test]
fn one_small_instruction_is_one_action() {
    let mut desk = Desk::new(&["button Bold", "button Italic"]);
    let mut model = Model::says(&[json!({"action": "tap", "n": 2})]);
    assert_eq!(go("click the second button", &mut desk, &mut model), Outcome::Done("Done: tap 2".into()));
    assert_eq!(model.asked.len(), 1);
}

#[test]
fn a_simple_command_needs_no_model() {
    let (mut desk, mut model) = (Desk::new(&["button Bold"]), Model::default());
    assert!(matches!(go("scroll down", &mut desk, &mut model), Outcome::Done(_)));
    assert!(model.asked.is_empty() && desk.did.len() == 1);
}
