//! Commands that run at once, without a model. Anything that is more than one simple thing goes to the model.
use viola_agent::action::{Action, Amount};
use viola_agent::instant::{instant, is_browser};

fn does(said: &str, app: &str) -> String {
    instant(said, app).map_or("-".into(), |a| a.describe())
}

#[test]
fn everywhere() {
    for (said, want) in [
        ("scroll down", "scroll down normal"),
        ("Scroll up a little bit.", "scroll up little"),
        ("scroll down a lot", "scroll down page"),
        ("page up", "scroll up page"),
        ("Viola, press enter", "key enter"),
        ("please hit the escape key", "key escape"),
        ("open notepad", "open_app notepad"),
        ("undo that please", "key ctrl+z"),
        ("undo", "key ctrl+z"),
    ] {
        assert_eq!(does(said, "notepad.exe"), want, "{said}");
    }
}

#[test]
fn only_in_a_browser() {
    for (said, want) in [("next tab", "key ctrl+tab"), ("go back", "back"), ("go forward", "key alt+right"), ("refresh this page", "key f5"), ("open a new tab", "key ctrl+t"), ("close this tab", "key ctrl+w"), ("find", "key ctrl+f")] {
        assert_eq!(does(said, "chrome.exe"), want, "{said}");
        assert_eq!(does(said, "notepad.exe"), "-", "{said}");
    }
    assert!(is_browser("MSEDGE.EXE") && !is_browser("explorer.exe"));
}

#[test]
fn a_task_is_for_the_model() {
    for said in ["", "open notepad and write hello", "scroll down to the end", "open my holiday pictures", "press win+r", "undo the last three edits in the photo", "find red shoes", "what is this"] {
        assert_eq!(does(said, "chrome.exe"), "-", "{said}");
    }
    assert_eq!(does(&format!("open {}", "a".repeat(80)), ""), "-");
    assert!(matches!(instant("scroll down one page", ""), Some(Action::Scroll { amount: Amount::Page, .. })));
}
