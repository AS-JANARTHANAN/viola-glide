//! What Viola is doing, as a word, a title and a colour: read from the note of a step.
use super::*;

/// Distinct visual action cue shown in the floating bar.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ActionCue {
    Reading,
    Moving,
    Clicking,
    Typing,
    Scrolling,
    Verifying,
    WaitingApproval,
    Paused,
    Success,
    Failure,
    Cancelled,
}

impl ActionCue {
    pub fn label(self) -> &'static str {
        match self {
            ActionCue::Reading => "Reading",
            ActionCue::Moving => "Moving",
            ActionCue::Clicking => "Click",
            ActionCue::Typing => "Typing",
            ActionCue::Scrolling => "Scroll",
            ActionCue::Verifying => "Verify",
            ActionCue::WaitingApproval => "Approve",
            ActionCue::Paused => "Paused",
            ActionCue::Success => "Done",
            ActionCue::Failure => "Failed",
            ActionCue::Cancelled => "Stopped",
        }
    }

    /// The pill's first line while she works.
    pub fn title(self) -> &'static str {
        match self {
            ActionCue::Reading => "Looking",
            ActionCue::Moving => "Working",
            ActionCue::Clicking => "Clicking",
            ActionCue::Typing => "Typing",
            ActionCue::Scrolling => "Scrolling",
            ActionCue::Verifying => "Checking",
            ActionCue::WaitingApproval => "Needs your OK",
            ActionCue::Paused => "Paused",
            ActionCue::Success => "Done",
            ActionCue::Failure => "Didn't work",
            ActionCue::Cancelled => "Stopped",
        }
    }

    pub fn color(self) -> u32 {
        match self {
            ActionCue::Reading => 0x2C86C9,
            ActionCue::Moving => ACCENT,
            ActionCue::Clicking => 0x7C5CF0,
            ActionCue::Typing => 0x7C5CF0,
            ActionCue::Scrolling => 0x2C86C9,
            ActionCue::Verifying => 0x0F8F7E,
            ActionCue::WaitingApproval => 0xB45309,
            ActionCue::Paused => 0xB45309,
            ActionCue::Success => 0x15803D,
            ActionCue::Failure => 0xC22750,
            ActionCue::Cancelled => 0x9F1239,
        }
    }

    pub fn from_note(note: &str) -> Self {
        let s = note.to_lowercase();
        if s.contains("fail") || s.contains("refused") || s.contains("error") {
            ActionCue::Failure
        } else if s.contains("stop") || s.contains("cancel") {
            ActionCue::Cancelled
        } else if s.contains("paus") {
            ActionCue::Paused
        } else if s.contains("waiting for you") || s.contains("allow") || s.contains("confirm") {
            ActionCue::WaitingApproval
        } else if s.contains("verify") || s.contains("check") {
            ActionCue::Verifying
        } else if s.contains("scroll") {
            ActionCue::Scrolling
        } else if s.contains("type") || s.contains("typing") {
            ActionCue::Typing
        } else if s.contains("tap") || s.contains("click") || s.contains("press") {
            ActionCue::Clicking
        } else if s.contains("read") || s.contains("starting") {
            ActionCue::Reading
        } else if s.contains("done") || s.contains("complete") {
            ActionCue::Success
        } else {
            ActionCue::Moving
        }
    }
}
