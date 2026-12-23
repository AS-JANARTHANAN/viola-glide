//! A model often sends the wrong number with the right name; the name wins, unless it could be several things.
mod common;

use common::screen;
use serde_json::json;
use viola_agent::agent::{is_direct, resolve_target, step_prompt, Options};

#[test]
fn the_name_wins() {
    let s = screen(&["button Seven", "button Eight", "button Nine"]);
    let mut reply = json!({"action": "tap", "n": 2, "name": "seven"});
    assert!(resolve_target(&mut reply, &s).is_some());
    assert_eq!(reply["n"], 1);
}

#[test]
fn a_right_number_stays() {
    let s = screen(&["button Seven", "button Seven"]);
    let mut reply = json!({"action": "tap", "n": 2, "name": "Seven"});
    assert_eq!(resolve_target(&mut reply, &s), None);
    assert_eq!(reply["n"], 2);
}

#[test]
fn the_nearest_of_several() {
    let s = screen(&["button Edit", "text Asha", "button Close", "button Edit"]);
    let mut reply = json!({"action": "tap", "n": 3, "name": "Edit"});
    resolve_target(&mut reply, &s);
    assert_eq!(reply["n"], 4);
}

#[test]
fn part_of_a_name_only_when_it_is_one_thing() {
    let s = screen(&["button Save as...", "button Close", "button Close all"]);
    let mut one = json!({"action": "tap", "n": 9, "name": "Save as"});
    resolve_target(&mut one, &s);
    assert_eq!(one["n"], 1);
    let mut two = json!({"action": "tap", "n": 9, "name": "clos"});
    assert_eq!(resolve_target(&mut two, &s), None);
    assert_eq!(two["n"], 9);
}

#[test]
fn small_instructions_are_told_from_tasks() {
    for goal in ["tap the third link", "scroll a little", "please click Save"] {
        assert!(is_direct(goal), "{goal}");
    }
    for goal in ["tap Save and close it", "find the third link", "type hello then save"] {
        assert!(!is_direct(goal), "{goal}");
    }
}

#[test]
fn what_the_model_is_told() {
    let past: Vec<String> = (1..=10).map(|i| format!("tap {i} -> ok")).collect();
    let opts = Options::default();
    let told = step_prompt("add it up", "typed 1", &past, &screen(&["button Seven"]), Some("it was grey"), true, &opts);
    for part in ["Goal: add it up", "typed 1", "Last action FAILED: it was grey", "Try another way", "1 [button] Seven", "Screen (notepad.exe)"] {
        assert!(told.contains(part), "{part}");
    }
    assert!(told.contains("tap 3 ->") && !told.contains("tap 2 ->"), "only the last eight steps");
    let mut empty = screen(&[]);
    empty.header.push("Page: https://example.com".into());
    assert!(step_prompt("x", "", &[], &empty, None, false, &opts).contains("scroll up or down"));
}
