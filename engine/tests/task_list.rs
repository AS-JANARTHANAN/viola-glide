//! Several actions from one reply: each runs only while the screen is still the one they were meant for.
mod common;

use common::{Desk, Model, Person};
use serde_json::{json, Value};
use viola_agent::agent::{changed_a_lot, effect, run, Options, Outcome, MAX_BATCH};

fn tap(n: usize, name: &str) -> Value {
    json!({"action": "tap", "n": n, "name": name})
}

fn go(desk: &mut Desk, says: &[Value]) -> (Outcome, Model) {
    let mut model = Model::says(says);
    let out = run("work out the sum please", desk, &mut model, &mut Person::default(), &Options { max_steps: 12, ..Options::default() });
    (out, model)
}

#[test]
fn a_list_costs_one_question() {
    let mut desk = Desk::new(&["button Seven", "button Plus", "button Equals"]);
    let (_, model) = go(&mut desk, &[json!({"actions": [tap(1, "Seven"), tap(2, "Plus"), tap(1, "Seven"), tap(3, "Equals")]})]);
    // the same press on an unchanged screen isn't done again right away, but another one in between is fine
    assert_eq!(desk.names(), ["tap 1", "tap 2", "tap 1", "tap 3"]);
    assert_eq!(model.asked.len(), 2);
}

#[test]
fn a_list_has_an_end() {
    let mut desk = Desk::new(&["button Seven", "button Plus"]);
    let many: Vec<Value> = (0..12).map(|i| if i % 2 == 0 { tap(1, "Seven") } else { tap(2, "Plus") }).collect();
    go(&mut desk, &[json!({"actions": many})]);
    assert_eq!(desk.did.len(), MAX_BATCH);
}

#[test]
fn the_rest_is_dropped_when_its_button_is_gone() {
    let mut desk = Desk::with(&["button Next", "button Save"], |_, s| {
        s.elements.remove(1);
    });
    let (_, model) = go(&mut desk, &[json!({"actions": [tap(1, "Next"), tap(2, "Save")]})]);
    assert_eq!(desk.names(), ["tap 1"]);
    assert_eq!(model.asked.len(), 2, "it looks again");
}

#[test]
fn the_rest_is_dropped_on_a_new_page() {
    let mut desk = Desk::with(&["button Next", "button Yes"], |_, s| s.title = "Page 2".into());
    go(&mut desk, &[json!({"actions": [tap(1, "Next"), tap(2, "Yes")]})]);
    assert_eq!(desk.names(), ["tap 1"]);
}

#[test]
fn a_later_action_without_a_name_is_not_trusted() {
    let mut desk = Desk::new(&["button Seven", "button Plus"]);
    go(&mut desk, &[json!({"actions": [tap(1, "Seven"), {"action": "tap", "n": 2}]})]);
    assert_eq!(desk.names(), ["tap 1"]);
}

#[test]
fn a_press_that_changed_nothing_is_not_repeated() {
    let mut desk = Desk::new(&["button Seven"]);
    let (_, model) = go(&mut desk, &[tap(1, "Seven"), tap(1, "Seven")]);
    assert_eq!(desk.did.len(), 1);
    assert!(model.asked[2].contains("NOT DONE AGAIN"));
}

#[test]
fn what_changed_is_said() {
    let before = common::screen(&["button Seven"]);
    assert_eq!(effect(&before, &before), "no visible change");
    let after = common::screen(&["text 7", "button Seven"]);
    assert_eq!(effect(&before, &after), "now shows: [text] 7");
    assert!(!changed_a_lot(&before, &after));
    let page = common::screen(&["text a", "text b", "text c", "button Seven"]);
    assert!(changed_a_lot(&before, &page));
}
