//! A model wraps its answer in all kinds of ways; and "wait 7 seconds" is told from "come back tomorrow".
use viola_agent::llm::{extract_json, short_wait};

#[test]
fn the_answer_is_found() {
    for text in [
        r#"{"action":"back"}"#,
        "```json\n{\"action\":\"back\"}\n```",
        r#"Sure! {"action":"back"} Anything else?"#,
        r#"{"action":"back"}{"action":"wait"}"#,
        r#"I use {n} here: {"action":"back"}"#,
        r#"வணக்கம் {"action":"back"}"#,
    ] {
        assert_eq!(extract_json(text).unwrap()["action"], "back", "{text}");
    }
    assert_eq!(extract_json(r#"{"text":"a } b"}"#).unwrap()["text"], "a } b");
}

#[test]
fn no_answer_in_it() {
    for text in ["", "I can't do that.", "{", "[1, 2]", r#"{"action": "ba"#] {
        assert!(extract_json(text).is_err(), "{text}");
    }
}

#[test]
fn a_short_wait() {
    let near = |text: &str, secs: f64| {
        let got = short_wait(text, 60.0).unwrap_or_else(|| panic!("{text}"));
        assert!(got >= secs && got < secs + 2.0, "{text}: {got}");
    };
    near("Please try again in 7.5s.", 7.5);
    near("try again in 600ms", 0.6);
    near(r#""retryDelay": "37s""#, 37.0);
}

#[test]
fn no_use_waiting() {
    for text in ["limit per day, try again in 5s", "(RPD) try again in 5s", "PerDay \"retryDelay\": \"5s\"", "try again in 200s", "try again later", ""] {
        assert_eq!(short_wait(text, 60.0), None, "{text}");
    }
}
