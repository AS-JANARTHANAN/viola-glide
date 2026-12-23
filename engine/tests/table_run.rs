//! A whole table: every row once, proof from the screen, and going on where it stopped.
mod common;

use std::path::PathBuf;

use common::{Desk, Model, Person};
use serde_json::{json, Value};
use viola_agent::action::Action;
use viola_agent::agent::Outcome;
use viola_agent::rows::{load_ledger, run, RowsOptions, Table};
use viola_agent::screen::Element;

/// A made-up form: the text typed into its field is in the list after "Save record".
fn form(works: bool) -> Desk {
    let mut typed = String::new();
    Desk::with(&["field Number", "button Save record"], move |a, s| match a {
        Action::Type { text, .. } => typed.clone_from(text),
        Action::Tap { .. } if works => {
            let n = s.elements.len() + 1;
            s.elements.push(Element { n, role: "item".into(), name: typed.clone(), value: String::new() });
        }
        _ => {}
    })
}

fn enter(key: &str) -> Value {
    json!({"actions": [{"action": "type", "n": 1, "name": "Number", "text": key}, {"action": "tap", "n": 2, "name": "Save record"}]})
}

fn table() -> Table {
    Table::parse("Number\nA-1\nA-2\nA-3").unwrap()
}

fn log(name: &str) -> PathBuf {
    let path = std::env::temp_dir().join(format!("viola-test-{}-{name}.jsonl", std::process::id()));
    let _ = std::fs::remove_file(&path);
    path
}

fn go(desk: &mut Desk, model: &mut Model, person: &mut Person, opts: &RowsOptions) -> Outcome {
    run("enter each number and press Save record", &table(), desk, model, person, opts)
}

#[test]
fn every_row_once_and_again_only_what_is_left() {
    let path = log("resume");
    let opts = RowsOptions { ledger: Some(path.clone()), ..RowsOptions::default() };
    let mut desk = form(true);
    let out = go(&mut desk, &mut Model::says(&[enter("A-1")]), &mut Person::default(), &opts);
    assert!(matches!(out, Outcome::Failed(s) if s.contains("at row 2 (A-2)") && s.contains("Nothing was marked failed")));

    // the same log, later: the first row isn't entered again
    let mut model = Model::says(&[enter("A-2"), enter("A-3")]);
    assert!(matches!(go(&mut desk, &mut model, &mut Person::default(), &opts), Outcome::Done(_)));
    let saved: Vec<&str> = desk.now.elements[2..].iter().map(|e| e.name.as_str()).collect();
    assert_eq!(saved, ["A-1", "A-2", "A-3"]);
    let entries = load_ledger(&path);
    assert!(entries.iter().all(|e| e.result == "done" && e.evidence.contains(&e.key)));
    assert_eq!(entries.len(), 3);
    let _ = std::fs::remove_file(path);
}

#[test]
fn a_row_that_is_there_already_is_not_entered_twice() {
    let mut desk = form(true);
    desk.now.elements.push(Element { n: 3, role: "item".into(), name: "A-1".into(), value: String::new() });
    let mut model = Model::says(&[enter("A-2"), enter("A-3")]);
    let out = go(&mut desk, &mut model, &mut Person::default(), &RowsOptions::default());
    assert!(matches!(out, Outcome::Done(_)));
    assert_eq!(desk.now.elements.iter().filter(|e| e.name == "A-1").count(), 1);
}

#[test]
fn done_without_proof_does_not_count() {
    let says: Vec<Value> = (0..9).map(|_| json!({"action": "done", "summary": "saved"})).collect();
    let out = go(&mut form(false), &mut Model::says(&says), &mut Person::default(), &RowsOptions::default());
    assert!(!matches!(out, Outcome::Done(_)), "{out:?}");
}

#[test]
fn limits_and_stop() {
    let few = RowsOptions { max_calls: 1, ..RowsOptions::default() };
    let out = go(&mut form(true), &mut Model::says(&[enter("A-1"), enter("A-2")]), &mut Person::default(), &few);
    assert!(matches!(out, Outcome::Failed(s) if s.contains("limit of 1 model calls") && s.contains("1 of 3 rows")));
    let mut person = Person { stops_after: Some(0), ..Person::default() };
    let out = go(&mut form(true), &mut Model::default(), &mut person, &RowsOptions::default());
    assert!(matches!(out, Outcome::Stopped(s) if s.contains("0 of 3 rows")));
}

#[test]
fn a_yes_in_the_task_is_for_that_button_only() {
    let goal = "press Submit for each";
    let confirm = json!({"action": "confirm", "n": 2, "name": "Submit", "summary": "send the form"});
    let mut desk = Desk::new(&["field Number", "button Submit"]);
    let mut person = Person::default();
    run(goal, &table(), &mut desk, &mut Model::says(std::slice::from_ref(&confirm)), &mut person, &RowsOptions::default());
    assert!(person.was_asked.is_empty() && desk.did.len() == 1);

    let mut desk = Desk::new(&["field Number", "button Delete"]);
    run(goal, &table(), &mut desk, &mut Model::says(std::slice::from_ref(&confirm)), &mut person, &RowsOptions::default());
    assert_eq!(person.was_asked.len(), 1);
    assert!(desk.did.is_empty());
}
