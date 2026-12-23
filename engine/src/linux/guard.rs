//! The user comes first: around the desktop, a guard that waits while they use the computer, and around the person at
//! the terminal, one that doesn't mistake a typed "yes" for an interruption.

use std::time::Duration;

use super::watch::Watch;
use crate::action::Action;
use crate::agent::{Desktop, User};
use crate::screen::Screen;

/// Any desktop, but only while the user's hands are off.
pub struct Guarded<D: Desktop> {
    pub inner: D,
    pub watch: Watch,
    /// How long they have to be quiet before Viola goes on.
    pub quiet: Duration,
}

impl<D: Desktop> Desktop for Guarded<D> {
    fn read(&mut self) -> Screen {
        self.inner.read()
    }

    fn perform(&mut self, action: &Action, approved: bool) -> Result<(), String> {
        let stopped = || Err("stopped by the user".to_string());
        if self.watch.stop_requested() || !self.watch.is_alive() {
            return stopped();
        }
        if let Some(e) = self.watch.take() {
            println!("      (you {}: paused until you're done)", e.describe());
            while self.watch.quiet_for() < self.quiet {
                if self.watch.stop_requested() {
                    return stopped();
                }
                std::thread::sleep(Duration::from_millis(50).min(self.quiet));
            }
            let _ = self.watch.take();
            return Err(format!(
                "Paused: the user {} while you worked, so nothing was done. The screen may have changed: read it \
                 again, then carry on.",
                e.describe()
            ));
        }
        self.inner.perform(action, approved)
    }
}

/// The person at the terminal: what they type to answer isn't an interruption.
pub struct Attended<U: User> {
    pub inner: U,
    pub watch: Watch,
}

impl<U: User> Attended<U> {
    /// Forgets the keys of an answer. The last one (Enter) may be reported a moment after the answer is there.
    fn answered(&self) {
        std::thread::sleep(Duration::from_millis(150));
        let _ = self.watch.take();
    }
}

impl<U: User> User for Attended<U> {
    fn confirm(&mut self, summary: &str, element: &str, app: &str) -> bool {
        let yes = self.inner.confirm(summary, element, app);
        self.answered();
        yes && !self.watch.stop_requested()
    }
    fn answer(&mut self, question: &str) -> Option<String> {
        let a = self.inner.answer(question);
        self.answered();
        a
    }
    fn progress(&mut self, step: usize, text: &str) {
        self.inner.progress(step, text);
    }
    fn stopped(&self) -> bool {
        self.inner.stopped() || self.watch.stop_requested()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::linux::watch::Press;
    use std::time::Instant;

    #[derive(Default)]
    struct Count(usize);
    impl Desktop for Count {
        fn read(&mut self) -> Screen {
            Screen::default()
        }
        fn perform(&mut self, _: &Action, _: bool) -> Result<(), String> {
            self.0 += 1;
            Ok(())
        }
    }

    fn guarded() -> Guarded<Count> {
        let watch = Watch::default();
        watch.started();
        Guarded { inner: Count(0), watch, quiet: Duration::from_millis(5) }
    }

    #[test]
    fn waits_for_the_user_and_reads_again() {
        let mut g = guarded();
        g.perform(&Action::Wait, false).unwrap();
        g.watch.saw(Press::Button(1), false, false, Instant::now());
        assert!(g.perform(&Action::Wait, false).unwrap_err().contains("clicked on the screen"));
        assert_eq!(g.inner.0, 1);
        g.perform(&Action::Wait, false).unwrap();
        assert_eq!(g.inner.0, 2);
    }

    #[test]
    fn nothing_is_done_without_a_way_to_stop_it() {
        let mut g = guarded();
        g.watch.lost();
        assert!(g.perform(&Action::Wait, false).is_err());
        let mut never = Guarded { inner: Count(0), watch: Watch::default(), quiet: Duration::ZERO };
        assert!(never.perform(&Action::Wait, false).is_err());
        assert_eq!(g.inner.0 + never.inner.0, 0);
    }

    #[test]
    fn a_typed_yes_is_an_answer_and_esc_twice_beats_it() {
        struct Yes(Watch, bool);
        impl User for Yes {
            fn confirm(&mut self, _: &str, _: &str, _: &str) -> bool {
                let esc = self.1;
                for _ in 0..2 {
                    self.0.saw(Press::Key(9), esc, false, Instant::now());
                }
                true
            }
            fn answer(&mut self, _: &str) -> Option<String> {
                // The Enter that ends the answer is reported a moment later.
                let w = self.0.clone();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(40));
                    w.saw(Press::Key(36), false, false, Instant::now());
                });
                Some("blue".into())
            }
            fn progress(&mut self, _: usize, _: &str) {}
            fn stopped(&self) -> bool {
                false
            }
        }
        for esc in [false, true] {
            let w = Watch::default();
            let mut a = Attended { inner: Yes(w.clone(), esc), watch: w.clone() };
            assert_eq!(a.answer("which?").as_deref(), Some("blue"));
            assert_eq!(w.take(), None, "the late Enter is part of the answer");
            assert_eq!(a.confirm("x", "Send", "mail"), !esc);
            assert_eq!(w.take(), None);
            assert_eq!(a.stopped(), esc);
        }
    }
}
