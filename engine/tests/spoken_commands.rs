//! English and Tamil sentences, and where each one goes: done at once, or a task for the model.
use viola_agent::brain::{goal_text, normalize, route, Route};

#[test]
fn the_name_in_front_is_left_out() {
    for said in ["Viola, open paint", "hey viola open paint", "please open paint", "வயோலா open paint"] {
        assert_eq!(goal_text(said), "open paint", "{said}");
    }
    assert_eq!(goal_text("violin lessons nearby"), "violin lessons nearby");
}

#[test]
fn tamil_becomes_the_same_command() {
    for (said, want) in [("அடுத்த டேப்", "next tab"), ("கீழே போ", "scroll down"), ("mela scroll pannu", "scroll up"), ("volume kammi pannu", "volume down"), ("அடுத்த பாடல்", "next track"), ("குரோம் ஓபன் பண்ணு", "open chrome"), ("notepad open pannu!", "open notepad")] {
        assert_eq!(normalize(said), want, "{said}");
    }
    let other = "இந்த படத்தை கொஞ்சம் bright பண்ணு";
    assert_eq!(normalize(other), other, "left as it was said");
}

#[test]
fn at_once() {
    assert_eq!(route("volume up"), Route::Media(0xaf));
    assert_eq!(route("Next track."), Route::Media(0xb0));
    assert_eq!(route("switch to vs code"), Route::Switch("code.exe".into()));
    assert_eq!(route("put chrome on the left and notepad on the right"), Route::Tile("chrome.exe".into(), "left".into(), "notepad.exe".into()));
    assert_eq!(route("snap paint to top right"), Route::Tile("mspaint.exe".into(), "top right".into(), String::new()));
    assert_eq!(route("open notepad"), Route::Launch("notepad.exe"));
    assert_eq!(route("open the garden project"), Route::Project("garden".into()));
    assert_eq!(route("open https://Example.com/A"), Route::Web("https://Example.com/A".into()));
    assert_eq!(route("previous window"), Route::Recall);
    assert_eq!(route("check system"), Route::Check);
}

#[test]
fn for_the_model() {
    for said in ["", "make the title bold", "switch to my bank", "open https://a@b.example", "open https:///x", "put chrome on the left and chrome on the right", "open registry editor"] {
        assert_eq!(route(said), Route::Task, "{said}");
    }
}
