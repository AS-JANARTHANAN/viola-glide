//! Whole tasks on the made-up Linux desktop in `linux_sim`: the real connections, the real rules and the real task
//! loop, from "read the window" to "done". What isn't tested here is a real Linux.

mod linux_sim;

use std::collections::VecDeque;
use std::io::{Read, Write};
use std::sync::{Arc, Mutex};

use linux_sim::{Sim, User, Window, BANK, BANK_PID, NOTES, TERMINAL};
use serde_json::{json, Value};
use viola_agent::action::Action;
use viola_agent::agent::{self, Desktop, Outcome, Planner};
use viola_agent::linux::app::{self, Way};
use viola_agent::linux::desktop::Machine;
use viola_agent::linux::watch::Watch;
use viola_agent::linux::words::OnLinux;
use viola_agent::linux::x11::X;
use viola_agent::linux::{check, pixels};
use viola_agent::llm::{ChatPlanner, Provider};

/// Answers with prepared steps. An element is named by its label, as a model would look it up on the screen.
struct Script {
    steps: VecDeque<Value>,
    seen: Arc<Mutex<Vec<String>>>,
}

fn script(steps: Vec<Value>) -> (Script, Arc<Mutex<Vec<String>>>) {
    let seen = Arc::<Mutex<Vec<String>>>::default();
    (Script { steps: steps.into(), seen: seen.clone() }, seen)
}

impl Planner for Script {
    fn decide(&mut self, system: &str, user: &str) -> Result<Value, String> {
        self.seen.lock().unwrap().push(format!("{system}\n{user}"));
        if system.contains("You check another agent's work") {
            return Ok(json!({"ok": user.contains("milk"), "why": "the list shows milk"}));
        }
        let mut step = self.steps.pop_front().ok_or("the script is over")?;
        if let Some(name) = step.get("on").and_then(Value::as_str).map(str::to_string) {
            // "3 [button] Add": the number in front of the label.
            let is_it = |l: &&str| l.split_once("] ").is_some_and(|(_, l)| l == name || l.starts_with(&format!("{name} =")));
            let line = user.lines().rev().find(is_it);
            let n = line.and_then(|l| l.split_whitespace().next()?.parse::<u64>().ok());
            step["n"] = json!(n.ok_or_else(|| format!("no {name} on the screen:\n{user}"))?);
        }
        Ok(step)
    }
}

struct Person {
    yes: bool,
    asked: Arc<Mutex<Vec<String>>>,
}

impl agent::User for Person {
    fn confirm(&mut self, _: &str, element: &str, _: &str) -> bool {
        self.asked.lock().unwrap().push(element.into());
        self.yes
    }
    fn answer(&mut self, _: &str) -> Option<String> {
        None
    }
    fn progress(&mut self, step: usize, text: &str) {
        println!("{step}. {text}");
    }
    fn stopped(&self) -> bool {
        false
    }
}

fn person(yes: bool) -> (Person, Arc<Mutex<Vec<String>>>) {
    let asked = Arc::<Mutex<Vec<String>>>::default();
    (Person { yes, asked: asked.clone() }, asked)
}

fn steps() -> Way {
    Way::Steps(agent::Options::default())
}

/// The number of an element on a fresh read.
fn n<M: Machine>(d: &mut app::Mine<M>, name: &str) -> usize {
    let s = d.read();
    s.elements.iter().find(|e| e.name == name).unwrap_or_else(|| panic!("no {name}:\n{}", s.text())).n
}

#[test]
fn a_whole_task() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let (p, seen) = script(vec![
        json!({"action": "type", "on": "Item", "text": "milk"}),
        json!({"action": "tap", "on": "Add"}),
        json!({"action": "type", "on": "Note", "text": "2 Liter, für Zoë: பால்"}),
        json!({"action": "tap", "on": "Keep note"}),
        json!({"action": "done", "summary": "milk is on the list"}),
    ]);
    let (user, asked) = person(false);
    let r = app::run(&mut d, "put milk on the shopping list and keep a note", &mut OnLinux(p), user, steps());
    assert_eq!(r, Outcome::Done("milk is on the list".into()));
    d.inner.machine.begin_read();
    let mut w = sim.world();
    assert_eq!(w.widget("/notes/list").name, "Items: milk");
    assert_eq!(w.saved.as_deref(), Some("2 Liter, für Zoë: பால்"), "typed key by key, some on borrowed keys");
    assert_eq!(w.pointer, (900, 700), "the user's pointer is back where it was");
    assert!(w.keymap.iter().skip(100 - 8).all(|k| k[0] < 0x0100_0000), "borrowed keys are given back");
    assert!(asked.lock().unwrap().is_empty(), "nothing here needed a yes");
    // The password was never even asked for, and nothing of the private windows reached the model.
    assert!(!w.calls.iter().any(|c| c.starts_with("/notes/secret") && (c.ends_with("GetText") || c.ends_with("CharacterCount"))));
    let prompts = seen.lock().unwrap().join("\n");
    assert!(prompts.contains("a Linux PC") && !prompts.contains("a Windows PC"));
    for hidden in ["hunter2", "4711", "123456", "secret-project"] {
        assert!(!prompts.contains(hidden), "{hidden}");
    }
    drop(w);
    sim.finish();
}

#[test]
fn deleting_needs_a_yes() {
    for yes in [false, true] {
        let sim = Sim::new();
        let mut d = sim.desktop();
        let i = n(&mut d, "Delete all");
        assert!(d.perform(&Action::Tap { n: i }, false).is_err(), "not without asking");
        assert_eq!(sim.world().deleted, 0);
        let (p, _) = script(vec![
            json!({"action": "confirm", "on": "Delete all", "summary": "empty the list"}),
            json!({"action": "ask", "question": "What now?"}),
        ]);
        let (user, asked) = person(yes);
        app::run(&mut d, "empty my list", &mut OnLinux(p), user, steps());
        assert_eq!(*asked.lock().unwrap(), ["Delete all"]);
        assert_eq!(sim.world().deleted, yes as usize);
        sim.finish();
    }
}

#[test]
fn payments_and_passwords_are_refused_even_with_a_yes() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let pay = n(&mut d, "Pay now");
    let e = d.perform(&Action::Tap { n: pay }, true).unwrap_err();
    let secret = n(&mut d, "Password");
    let e2 = d.perform(&Action::Type { n: secret, text: "x".into() }, true).unwrap_err();
    println!("{e}\n{e2}");
    let mut w = sim.world();
    assert!(w.pressed.is_empty(), "{:?}", w.pressed);
    assert_eq!(w.text("/notes/secret"), "hunter2");
    drop(w);
    sim.finish();
}

#[test]
fn a_covered_button_is_not_clicked() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let i = n(&mut d, "Keep note");
    // Something of another program without a title bar, right over the button.
    sim.world().windows.push(Window {
        id: 0x00c0_0001,
        frame: 0x00c0_0001,
        rect: [110, 260, 250, 60],
        title: "volume".into(),
        class: "osd\0Osd\0",
        pid: 77,
        mapped: true,
    });
    let e = d.perform(&Action::Tap { n: i }, false).unwrap_err();
    assert!(e.contains("covering"), "{e}");
    assert!(sim.world().pressed.is_empty());
    sim.world().windows.pop();
    d.perform(&Action::Tap { n: i }, false).unwrap();
    assert_eq!(sim.world().saved.as_deref(), Some("old"));
    sim.finish();
}

#[test]
fn private_windows_are_neither_read_nor_pictured() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let list = app::list(&mut d.inner.machine);
    assert!(list.contains("Shopping") && list.contains("private") && list.contains("blocked"), "{list}");
    assert!(!list.contains("4711") && !list.contains("secret-project"), "{list}");
    // The bank page comes to the front.
    sim.world().active = BANK;
    let s = d.read().text();
    assert!(s.contains("(hidden)") && !s.contains("4711") && !s.contains("123456"), "{s}");
    assert!(!sim.world().calls.iter().any(|c| c.starts_with("/bank/")), "its contents aren't even asked for");
    assert!(d.inner.machine.picture(BANK).is_err());
    assert!(d.inner.machine.picture(TERMINAL).is_err());
    // It lies over a part of the shopping window now: that part is black in the picture.
    let mut w = sim.world();
    let bank = w.windows.remove(1);
    w.windows.push(bank);
    drop(w);
    let (wide, high, rgb) = d.inner.machine.picture(NOTES).unwrap();
    assert_eq!((wide, high, rgb.len()), (400, 360, 400 * 360 * 3));
    let colour = |x: usize, y: usize| &rgb[(y * wide + x) * 3..][..3];
    assert_eq!(colour(5, 5), [0, 0, 0x60], "the app itself");
    assert_eq!(colour(320, 200), [0, 0, 0], "the bank's window");
    assert_eq!(colour(297, 80), [0, 0, 0], "and its title bar");
    assert!(!rgb.chunks(3).any(|p| p == [0, 0, 0x80]), "nothing of the bank anywhere");
    assert!(pixels::on_screen([0, 0, 10, 10], 1000, 800).is_some());
    sim.finish();
}

#[test]
fn esc_twice_and_a_click_of_the_user_stop_the_typing() {
    for (what, says) in [(User::Clicks, "Paused"), (User::EscTwice, "")] {
        let sim = Sim::new();
        let mut d = sim.desktop();
        let i = n(&mut d, "Note");
        sim.world().interrupt = Some((5, what));
        let long = "a long note that goes on and on";
        let e = d.perform(&Action::Type { n: i, text: long.into() }, false).unwrap_err();
        assert!(e.contains(says), "{e}");
        let got = sim.world().text("/notes/note");
        assert!(got.len() < 12 && long.starts_with(&got), "stopped at once: {got}");
        assert_eq!(d.watch.stop_requested(), what == User::EscTwice);
        let next = d.perform(&Action::Tap { n: 2 }, false);
        assert!(next.is_err(), "the next step waits, or never comes");
        assert!(sim.world().pressed.is_empty());
        sim.finish();
    }
}

#[test]
fn esc_twice_ends_the_task() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    sim.world().interrupt = Some((3, User::EscTwice));
    let (p, _) = script(vec![json!({"action": "type", "on": "Note", "text": "abcdefghijkl"}), json!({"action": "tap", "on": "Add"})]);
    let r = app::run(&mut d, "write a note", &mut OnLinux(p), person(true).0, steps());
    assert!(matches!(r, Outcome::Stopped(_)), "{r:?}");
    assert!(sim.world().pressed.is_empty());
    sim.finish();
}

#[test]
fn nothing_runs_once_the_keys_cant_be_watched() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    // The connection that listens breaks.
    d.watch.lost();
    let r = app::run(&mut d, "scroll down", &mut script(vec![]).0, person(true).0, steps());
    assert!(matches!(r, Outcome::Failed(_)), "{r:?}");
    for missing in ["XInputExtension", "XTEST", "X-Resource"] {
        let sim = Sim::new();
        sim.world().without.push(missing);
        let e = sim.x().and_then(|x| x.listen(Watch::default())).unwrap_err();
        assert!(e.contains("missing"), "{e}");
    }
    let e = X::connect(Sim::new().display(), None, 0).err().unwrap();
    assert!(e.contains("Authorization required"), "{e}");
}

#[test]
fn an_app_that_answers_late_is_not_asked_twice() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let i = n(&mut d, "Add");
    sim.world().widget("/notes/add").slow = true;
    d.perform(&Action::Tap { n: i }, false).unwrap();
    assert_eq!(sim.world().pressed, ["/notes/add"]);
    // The late answer isn't taken for the answer to the next question.
    std::thread::sleep(std::time::Duration::from_millis(400));
    assert!(d.read().text().contains("[button] Add"));
    sim.finish();
}

#[test]
fn what_changed_since_the_read_is_not_pressed() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let i = n(&mut d, "Add");
    sim.world().widget("/notes/add").name = "Delete account".into();
    let e = d.perform(&Action::Tap { n: i }, false).unwrap_err();
    assert!(e.contains("changed"), "{e}");
    assert!(sim.world().pressed.is_empty());
    sim.finish();
}

#[test]
fn windows_come_forward_and_go_away() {
    let sim = Sim::new();
    // Another app of the user's is in front.
    let mut d = sim.desktop();
    n(&mut d, "Add");
    app::act(&mut d, r#"{"action":"window","do":"minimize","app":"shopping"}"#, false).unwrap();
    assert!(!sim.world().windows.iter().find(|w| w.id == NOTES).unwrap().mapped);
    app::act(&mut d, r#"{"action":"window","do":"front","app":"shopping"}"#, false).unwrap();
    assert_eq!(sim.world().active, NOTES);
    let shown = app::act(&mut d, r#"{"action":"tap","name":"add"}"#, false).unwrap();
    assert!(shown.starts_with("ok: ") && shown.contains("[button] Add"), "{shown}");
    assert!(app::act(&mut d, r#"{"action":"tap","name":"Nothing"}"#, false).is_err());
    assert!(app::act(&mut d, "{", false).is_err());
    sim.finish();
}

#[test]
fn simple_commands_need_no_model() {
    let sim = Sim::new();
    let mut d = sim.desktop();
    let r = app::simple(&mut d, "check system", || "all fine".into());
    assert_eq!(r, Some(Ok("all fine".into())));
    assert_eq!(app::simple(&mut d, "put milk on the list", String::new), None);
    assert!(app::simple(&mut d, "volume up", String::new).unwrap().unwrap_err().contains("Linux"));
    app::simple(&mut d, "open https://example.com", String::new).unwrap().unwrap();
    assert_eq!(sim.world().started, ["open https://example.com"]);
    sim.finish();
}

#[test]
fn doctor_says_what_is_missing() {
    let sim = Sim::new();
    let ready = check::checks(sim.x(), sim.x().and_then(|x| x.listen(Watch::default())), Ok(sim.access()), true);
    for c in &ready {
        println!("{} {} {}", c.ok, c.name, c.detail);
        assert!(c.ok || !c.required, "{}: {}", c.name, c.detail);
    }
    assert!(ready.iter().any(|c| c.detail == "2 apps can be read"));
    assert!(ready.iter().any(|c| c.detail.contains("experimental")));
    let none = check::checks(Err("no screen".into()), Err("no keys".into()), Err("no service".into()), false);
    assert!(none.iter().all(|c| !c.ok));
    sim.finish();
}

/// The real model client, against a chat server on this computer that gives prepared answers.
#[test]
fn a_task_with_the_real_model_client() {
    let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let base_url = format!("http://{}/v1", l.local_addr().unwrap());
    let asked = Arc::<Mutex<Vec<String>>>::default();
    let log = asked.clone();
    std::thread::spawn(move || {
        let (mut script, _) = script(vec![
            json!({"action": "type", "on": "Item", "text": "milk"}),
            json!({"action": "tap", "on": "Add"}),
            json!({"action": "done", "summary": "milk is on the list"}),
        ]);
        for s in l.incoming() {
            let mut s = s.unwrap();
            let (mut data, mut b) = (Vec::new(), [0u8; 4096]);
            let body = loop {
                let k = s.read(&mut b).unwrap();
                data.extend(&b[..k]);
                let text = String::from_utf8_lossy(&data).into_owned();
                let Some((head, body)) = text.split_once("\r\n\r\n") else { continue };
                let len = head.to_lowercase().split("content-length: ").nth(1).and_then(|r| r.lines().next()?.trim().parse::<usize>().ok());
                if body.len() >= len.unwrap_or(0) {
                    break body.to_string();
                }
            };
            log.lock().unwrap().push(body.clone());
            let v: Value = serde_json::from_str(&body).unwrap();
            let part = |i: usize| v["messages"][i]["content"].as_str().unwrap_or("").to_string();
            let reply = script.decide(&part(0), &part(1)).unwrap().to_string();
            let out = json!({"choices": [{"message": {"content": reply}}], "usage": {"total_tokens": 10}}).to_string();
            write!(s, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{out}", out.len()).unwrap();
        }
    });
    let provider = Provider { name: "custom".into(), base_url, model: "made-up".into(), api_key: None, json_mode: true };
    let sim = Sim::new();
    let mut d = sim.desktop();
    let mut planner = OnLinux(ChatPlanner::new(provider));
    let r = app::run(&mut d, "put milk on the shopping list", &mut planner, person(false).0, steps());
    assert_eq!(r, Outcome::Done("milk is on the list".into()));
    assert_eq!(sim.world().widget("/notes/list").name, "Items: milk");
    let all = asked.lock().unwrap().join("\n");
    assert!(all.contains("a Linux PC") && !all.contains("hunter2") && !all.contains("4711"));
    assert_eq!(sim.world().windows.iter().filter(|w| w.pid == BANK_PID).count(), 1);
    sim.finish();
}
