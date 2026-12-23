//! Every action a model may send, how it is read, and what is said when it can't be.
use serde_json::{json, Value};
use viola_agent::action::{Action, Amount, TabsOp, WindowOp};

fn read(v: Value) -> Action {
    Action::from_json(&v).unwrap_or_else(|e| panic!("{v}: {e}"))
}

#[test]
fn all_of_them() {
    let all = [
        (json!({"action": "tap", "n": 7}), "tap 7"),
        (json!({"action": "CLICK", "n": "7"}), "tap 7"),
        (json!({"action": "type", "n": 3, "text": 12}), "type 3 12"),
        (json!({"action": "key", "keys": "enter"}), "key enter"),
        (json!({"action": "key", "text": "tab"}), "key tab"),
        (json!({"action": "scroll"}), "scroll down normal"),
        (json!({"action": "scroll", "dir": "UP", "amount": "little"}), "scroll up little"),
        (json!({"action": "drag", "n": 1, "to": 2}), "drag 1 to 2"),
        (json!({"action": "back"}), "back"),
        (json!({"action": "read"}), "wait"),
        (json!({"action": "open_url", "url": "https://example.com"}), "open_url https://example.com"),
        (json!({"action": "open_path", "path": "C:/a"}), "open_path C:/a"),
        (json!({"action": "open_app", "app": "paint"}), "open_app paint"),
        (json!({"action": "window", "do": "focus", "app": "chrome"}), "window front chrome"),
        (json!({"action": "tabs", "do": "close", "match": "news"}), "tabs close news"),
        (json!({"action": "ask", "question": "?"}), "ask"),
        (json!({"summary": "ready"}), "done"),
        (json!({"action": "confirm", "n": 2, "summary": "s"}), "confirm 2"),
    ];
    for (v, said) in all {
        assert_eq!(read(v).describe(), said);
    }
}

#[test]
fn words_for_the_same_thing() {
    for (word, op) in [("minimize", WindowOp::Minimize), ("maximize", WindowOp::Maximize), ("restore", WindowOp::Front), ("minimize_all", WindowOp::ShowDesktop)] {
        assert!(matches!(read(json!({"action": "window", "do": word})), Action::Window { what, .. } if what == op));
    }
    for (word, op) in [("close_others", TabsOp::CloseOthers), ("switch", TabsOp::Switch)] {
        assert!(matches!(read(json!({"action": "tabs", "do": word})), Action::Tabs { what, .. } if what == op));
    }
    assert!(Amount::Little.notches() < Amount::Normal.notches() && Amount::Normal.notches() < Amount::Page.notches());
}

#[test]
fn what_is_wrong_is_said() {
    for (v, said) in [
        (json!({}), "no \"action\""),
        (json!({"action": "run"}), "unknown action \"run\""),
        (json!({"action": "tap"}), "tap needs \"n\""),
        (json!({"action": "tap", "n": 0}), "tap needs \"n\""),
        (json!({"action": "tap", "n": -3}), "tap needs \"n\""),
        (json!({"action": "drag", "n": 1}), "drag needs \"to\""),
        (json!({"action": "window", "do": "burn"}), "burn"),
        (json!({"action": "tabs"}), "tabs: do must be"),
        (json!([1, 2]), "no \"action\""),
    ] {
        let e = Action::from_json(&v).unwrap_err();
        assert!(e.contains(said), "{v}: {e}");
    }
}
