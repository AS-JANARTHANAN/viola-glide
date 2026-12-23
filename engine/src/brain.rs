//! One deterministic dispatch table used by the CLI and desktop. No free-form shell commands.
use crate::{gates, instant};
use regex::Regex;
use std::sync::OnceLock;

#[derive(Debug, PartialEq)]
pub enum Route {
    Launch(&'static str),
    Media(u8),
    Switch(String),
    Tile(String, String, String),
    Project(String),
    Web(String),
    Check,
    Recall,
    Task,
}

pub fn goal_text(input: &str) -> &str {
    static WAKE: OnceLock<Regex> = OnceLock::new();
    let wake = WAKE.get_or_init(|| Regex::new(r"(?i)^(?:(?:hey\s+)?(?:[vbw][iey]{0,2}[oa]{1,2}l{1,2}a|பியோலா|பயோலா|வியோலா|வயோலா|வியலா|வயலா|வியாலா|வியோல)(?:[,\s:]+|$)|please\s+)+").unwrap());
    let text = input.trim();
    text[wake.find(text).map_or(0, |m| m.end())..].trim()
}

fn app(name: &str) -> Option<&'static str> {
    match name {
        "vs code" | "visual studio code" | "vscode" => Some("code.exe"),
        "calculator" | "calc" => Some("calculatorapp.exe"),
        _ => gates::app_exe(name).ok(),
    }
}

/// Exact aliases only. Unrecognised mixed-language goals pass through unchanged.
pub fn normalize(input: &str) -> String {
    let raw = goal_text(input);
    let g = raw.trim_end_matches(['!', '.']).trim().to_lowercase();
    let mapped = match g.as_str() {
        "அடுத்த டேப்"
        | "அடுத்த டேபுக்கு போ"
        | "adutha tab"
        | "next tab po"
        | "next tab ku po"
        | "அடுத்த தாவல்" => "next tab",
        "கீழே ஸ்க்ரோல் பண்ணு"
        | "கீழே போ"
        | "கீழே நகர்த்து"
        | "keela scroll pannu"
        | "scroll down pannu"
        | "keezha scroll pannu" => "scroll down",
        "மேலே ஸ்க்ரோல் பண்ணு" | "மேலே போ" | "மேலே நகர்த்து" | "mela scroll pannu" | "scroll up pannu" => {
            "scroll up"
        }
        "சத்தத்தைக் குறை"
        | "சத்தத்தை குறை"
        | "சத்தம் குறை"
        | "volume kammi pannu"
        | "volume korai"
        | "sound kammi pannu" => "volume down",
        "சத்தத்தை அதிகப்படுத்து"
        | "சத்தத்தை கூட்டு"
        | "சத்தம் கூட்டு"
        | "volume increase pannu"
        | "volume kootu"
        | "sound increase pannu" => "volume up",
        "அடுத்த பாட்டு போடு" | "அடுத்த பாடல்" | "next song podu" | "adutha paatu podu" => {
            "next track"
        }
        "முந்தைய பாடல்" | "previous song podu" => "previous track",
        "இந்த ப்ராஜெக்டை திற"
        | "இந்த புராஜெக்ட்டை திற"
        | "intha project open pannu"
        | "indha project open pannu" => "open this project",
        "முந்தைய விண்டோக்கு போ" | "previous window ku po" | "go back to the previous window" => {
            "previous window"
        }
        _ => {
            for suffix in [
                " open pannu",
                " open pannunga",
                " open pannidu",
                " திற",
                " திறக்கவும்",
                " ஓபன் பண்ணு",
                " ஓபன் பண்ணுங்க",
            ] {
                if let Some(name) = g.strip_suffix(suffix) {
                    let name = match name.trim() {
                        "நோட்பேட்" | "நோட்பேடை" | "நோட்பேட" => {
                            "notepad"
                        }
                        "குரோம்" | "க்ரோம்" | "குரோமை" | "கூகுள் குரோம்" => {
                            "chrome"
                        }
                        "கால்குலேட்டர்" | "கால்குலேட்டரை" | "கணிப்பான்" => {
                            "calculator"
                        }
                        "ஃபைல் எக்ஸ்ப்ளோரர்" | "பைல் எக்ஸ்ப்ளோரர்" => {
                            "file explorer"
                        }
                        "பெயிண்ட்" => "paint",
                        "எட்ஜ்" => "edge",
                        other => other,
                    };
                    if gates::app_exe(name).is_ok() || name.ends_with(" project") {
                        return format!("open {name}");
                    }
                }
            }
            return raw.to_owned();
        }
    };
    mapped.to_owned()
}

pub fn route(input: &str) -> Route {
    use Route::*;
    let normalized = normalize(input);
    let goal = normalized.trim_end_matches(['.', '!']);
    let g = goal.to_lowercase();
    match g.as_str() {
        "previous window" | "go back to previous window" => return Recall,
        "check system" | "check my setup" | "run diagnostics" => return Check,
        "volume up" | "turn up the volume" => return Media(0xaf),
        "volume down" | "turn down the volume" => return Media(0xae),
        "toggle mute" => return Media(0xad),
        "play pause" | "play or pause" => return Media(0xb3),
        "next track" => return Media(0xb0),
        "previous track" => return Media(0xb1),
        _ => {}
    }
    if let Some(name) = g.strip_prefix("switch to ") {
        if let Some(exe) = app(name) {
            return Switch(exe.into());
        }
    }
    static TILE: OnceLock<Regex> = OnceLock::new();
    let tile = TILE.get_or_init(|| Regex::new(r"^(?:put|tile|move|snap) ([a-z ]+?) (?:on (?:the )?|to (?:the )?)?((?:top |bottom )?(?:left|right))(?: and ([a-z ]+?) (?:on (?:the )?|to (?:the )?)?right)?$").unwrap());
    if let Some(c) = tile.captures(&g) {
        if let Some(exe) = app(&c[1]) {
            let other = match c.get(3) {
                None => "",
                Some(name) => match app(name.as_str()) {
                    Some(second) if second != exe && &c[2] == "left" => second,
                    _ => return Task,
                },
            };
            return Tile(exe.into(), c[2].into(), other.into());
        }
    }
    if let Some(name) = g.strip_prefix("open ") {
        if let Some(p) = name
            .strip_suffix(" project")
            .or_else(|| name.strip_prefix("project "))
        {
            return Project(p.trim_start_matches("the ").trim().into());
        }
        if (name.starts_with("https://") || name.starts_with("http://"))
            && !name.contains(char::is_whitespace)
            && !name.contains(['\\', '"', '@'])
            && name
                .split_once("://")
                .is_some_and(|(_, s)| !s.starts_with('/') && !s.is_empty())
        {
            return Web(goal[5..].to_owned());
        }
    }
    if g.len() < 96 {
        if let Some(crate::action::Action::OpenApp { app }) = instant::instant(&g, "") {
            if let Ok(exe) = gates::app_exe(&app) {
                return Launch(exe);
            }
        }
    }
    Task
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn voice_and_text_share_routes() {
        for s in [
            "open Notepad",
            "Viola, open notepad.",
            "வியோலா, notepad open pannu",
            "hey viola open notepad",
        ] {
            assert_eq!(route(s), Route::Launch("notepad.exe"));
        }
        assert_eq!(
            goal_text("I will ask Viola later"),
            "I will ask Viola later"
        );
        assert_eq!(
            route("open https://Example.org/Path"),
            Route::Web("https://Example.org/Path".into())
        );
        assert_eq!(
            route("open the Acme project"),
            Route::Project("acme".into())
        );
        assert_eq!(route("volume down"), Route::Media(174));
        assert_eq!(
            route("put Chrome on the left and VS Code on the right"),
            Route::Tile("chrome.exe".into(), "left".into(), "code.exe".into())
        );
    }
    #[test]
    fn multilingual_equivalents() {
        for group in [
            ["open notepad", "நோட்பேடை திற", "notepad open pannu"],
            [
                "open calculator",
                "கால்குலேட்டரை திற",
                "calculator open pannunga",
            ],
            [
                "open chrome",
                "பியோலா, குரோம் ஓபன் பண்ணு",
                "biola chrome open pannu",
            ],
            ["volume up", "சத்தம் கூட்டு", "volume kootu"],
            ["volume down", "சத்தத்தைக் குறை", "volume kammi pannu"],
            ["next track", "அடுத்த பாட்டு போடு", "next song podu"],
            [
                "open this project",
                "இந்த ப்ராஜெக்டை திற",
                "intha project open pannu",
            ],
            [
                "previous window",
                "முந்தைய விண்டோக்கு போ",
                "previous window ku po",
            ],
        ] {
            let target = route(group[0]);
            assert_ne!(target, Route::Task);
            for phrase in group {
                assert_eq!(route(phrase), target, "{phrase}");
            }
        }
        for group in [
            ["next tab", "அடுத்த டேப்", "adutha tab"],
            ["scroll down", "கீழே போ", "keela scroll pannu"],
            ["scroll up", "மேலே போ", "mela scroll pannu"],
        ] {
            for phrase in group {
                assert_eq!(normalize(phrase), group[0]);
            }
        }
        assert_eq!(normalize("மின்னஞ்சல் draft பண்ணு"), "மின்னஞ்சல் draft பண்ணு");
    }
    #[test]
    fn no_partial_execution() {
        for bad in [
            "open notepad and type hi",
            "start cmd",
            "open powershell",
            "open file://x",
            "open https://a.org then go back",
            "open https://me@x.com",
            "put chrome left and chrome right",
            "send email",
            "press enter",
        ] {
            assert_eq!(route(bad), Route::Task, "{bad}");
        }
    }
}
