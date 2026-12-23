//! What Viola is doing, as one mood: read from her progress note and shown on the bar.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mood {
    Idle,
    Silent,
    Listening,
    Thinking,
    Working,
    Waiting,
    Success,
    Cancelled,
    Failure,
}

impl Mood {
    pub fn label(self) -> &'static str {
        match self {
            Mood::Idle => "Idle",
            Mood::Silent => "Silent",
            Mood::Listening => "Listening",
            Mood::Thinking => "Thinking",
            Mood::Working => "Working",
            Mood::Waiting => "Waiting",
            Mood::Success => "Done",
            Mood::Cancelled => "Stopped",
            Mood::Failure => "Retry",
        }
    }
}

/// Maps status notes to a mascot mood when an explicit mood isn't supplied.
pub fn mood_for(note: &str) -> Mood {
    let text = note.to_lowercase();
    if text.contains("fail") || text.contains("refused") || text.contains("error") {
        Mood::Failure
    } else if text.contains("stop") || text.contains("cancel") {
        Mood::Cancelled
    } else if text.contains("paus") || text.contains("waiting for you") || text.contains("allow") {
        Mood::Waiting
    } else if text.contains("done") || text.contains("complete") || text.contains("verified") {
        Mood::Success
    } else if text.contains("silent") {
        Mood::Silent
    } else if text.contains("listen") {
        Mood::Listening
    } else if text.is_empty()
        || text.contains("waiting for what")
        || text.contains("starting")
        || text.contains("thinking")
        || text.contains("check")
        || text.contains("verify")
        || text.contains("next instruction")
    {
        Mood::Thinking
    } else {
        Mood::Working
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mood_follows_the_note() {
        assert_eq!(mood_for("You're using it: paused"), Mood::Waiting);
        assert_eq!(mood_for("Starting: the quiz"), Mood::Thinking);
        assert_eq!(mood_for("Now: tap Next question"), Mood::Working);
        assert_eq!(mood_for("Click failed"), Mood::Failure);
        assert_eq!(mood_for("Stopped by user"), Mood::Cancelled);
        assert_eq!(mood_for("Done: opened Notepad"), Mood::Success);
    }
}
