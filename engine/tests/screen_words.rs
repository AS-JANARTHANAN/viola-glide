//! The screen as text: short enough to be quick, complete enough to be right.
mod common;

use common::screen;
use viola_agent::screen::{compact, has_word, tidy, Screen};

#[test]
fn one_line_for_each_element() {
    let s = screen(&["button Compose", "field Search = shoes", "field"]);
    assert_eq!(s.text(), "Window: Notes (Notepad)\n1 [button] Compose\n2 [field] Search = shoes\n3 [field]");
    assert_eq!(s.element(2).unwrap().value, "shoes");
    assert!(s.element(9).is_none());
}

#[test]
fn it_says_when_there_is_more() {
    let s = Screen { truncated: true, ..screen(&["button A"]) };
    assert!(s.text().ends_with("(more below: scroll)"));
    let many = screen(&["button A", "button B", "button C"]).text();
    assert_eq!(compact(&many, 2, 999).lines().last(), Some("(more below: scroll)"));
}

#[test]
fn repeats_go_and_fields_stay() {
    let got = compact("1 [button] Steam Steam\n2 [text] Steam\n3 [field] Name\n4 [text] Name\n5 [field]\n6 [button]\n7 [field]", 70, 3000);
    assert_eq!(got, "1 [button] Steam\n3 [field] Name\n5 [field]\n7 [field]", "two empty fields are two fields");
}

#[test]
fn a_cut_is_marked() {
    let line = format!("1 [link] {}", "word ".repeat(40));
    assert!(compact(&line, 70, 3000).ends_with('…'));
    assert!(tidy(&"a".repeat(50), 10).chars().count() <= 11);
}

#[test]
fn whole_words_only() {
    assert!(has_word("Order A-12 saved", "a-12"));
    assert!(has_word("இது சரி", "சரி"));
    for text in ["Order A-123", "BA-12", ""] {
        assert!(!has_word(text, "A-12"), "{text}");
    }
}

#[test]
fn typed_is_not_saved() {
    assert_eq!(screen(&["field Number = A-12"]).shown_outside_fields("A-12"), None);
    assert_eq!(screen(&["field Number = A-12", "item A-12 Asha"]).shown_outside_fields("A-12").as_deref(), Some("2 [item] A-12 Asha"));
    assert_eq!(screen(&["item A-12"]).shown_outside_fields(" "), None);
}

#[test]
fn a_closed_window_is_known() {
    assert!(Screen::closed("notepad.exe").target_closed());
    assert!(!screen(&[]).target_closed() && !screen(&[]).has_readable_text());
}
