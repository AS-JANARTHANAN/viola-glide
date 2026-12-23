//! Which buttons need a yes, which are never pressed, and which are harmless.
use viola_agent::gates::{check_drag, check_select, check_tap, check_type, needs_approval};

#[test]
fn these_need_a_yes() {
    for label in ["Send", "Delete", "Post", "Submit", "Install now", "Buy now", "Place your order", "Uninstall", "Sign out", "Save changes", "I agree", "அனுப்பு", "நீக்கு"] {
        assert!(needs_approval(label), "{label}");
        assert!(check_tap(label, false).is_err(), "{label}");
        assert!(check_tap(label, true).is_ok(), "{label}");
    }
}

#[test]
fn these_do_not() {
    for label in ["Save", "Open", "Next", "Bold", "Sender", "Postcode", "Close", ""] {
        assert!(check_tap(label, false).is_ok(), "{label}");
        assert!(check_tap(label, true).is_err(), "a yes for something else: {label}");
    }
}

#[test]
fn never_a_payment() {
    for label in ["UPI", "Credit card", "Pay now", "Net banking", "EMI", "பணம் செலுத்த"] {
        for yes in [false, true] {
            assert!(check_tap(label, yes).is_err(), "{label}");
            assert!(check_select(label, yes).is_err(), "{label}");
        }
    }
    assert!(check_select("Cash on delivery", false).is_ok());
}

#[test]
fn choosing_is_not_doing() {
    assert!(check_select("Delete", false).is_ok(), "an answer in a quiz");
    assert!(check_select("I accept the terms", false).is_err());
    assert!(check_select("I accept the terms", true).is_ok());
}

#[test]
fn typing_and_dragging() {
    assert!(check_type("Search", false).is_ok());
    assert!(check_type("Search", true).is_err());
    assert!(check_type("Card number", false).is_err());
    assert!(check_drag("Explorer.EXE").is_err(), "it would move files");
    assert!(check_drag("mspaint.exe").is_ok());
}
