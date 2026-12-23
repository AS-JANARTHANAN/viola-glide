//! Noticing the user: Esc twice stops everything, and any key, click or scroll of theirs interrupts. The display
//! server reports every press together with the device it came from. Viola's own presses come from the test device
//! ("XTEST"), and so may a remote-control program's, so only the exact presses she has just announced are hers.

use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// Two Esc presses this close together stop everything.
pub const ESC_TWICE: Duration = Duration::from_millis(1200);
/// An announced press that never came is forgotten after this.
const ANNOUNCED_FOR: Duration = Duration::from_secs(2);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Press {
    Key(u8),
    Button(u8),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Event {
    Escape,
    Key,
    Click,
    Scroll,
}

impl Event {
    pub fn describe(self) -> &'static str {
        match self {
            Event::Escape | Event::Key => "typed on the keyboard",
            Event::Click => "clicked on the screen",
            Event::Scroll => "scrolled",
        }
    }
}

/// The devices X makes for programs that press keys.
pub fn is_test_device(name: &str) -> bool {
    name.contains("XTEST")
}

#[derive(Debug, Default)]
struct Seen {
    last: Option<Instant>,
    pending: Option<Event>,
    esc: Option<Instant>,
    stop: bool,
    announced: VecDeque<(Press, Instant)>,
    alive: bool,
}

/// Shared by the thread that listens and the one that works.
#[derive(Debug, Clone, Default)]
pub struct Watch(Arc<Mutex<Seen>>);

impl Watch {
    fn with<R>(&self, f: impl FnOnce(&mut Seen) -> R) -> R {
        f(&mut self.0.lock().unwrap_or_else(|p| p.into_inner()))
    }

    /// Viola is about to press this herself.
    pub fn announce(&self, p: Press, at: Instant) {
        self.with(|s| s.announced.push_back((p, at)));
    }

    /// A press the display server saw. `escape`: this key is an Esc key; `test`: it came from a test device.
    pub fn saw(&self, p: Press, escape: bool, test: bool, at: Instant) {
        self.with(|s| {
            while s.announced.front().is_some_and(|(_, t)| at.saturating_duration_since(*t) > ANNOUNCED_FOR) {
                s.announced.pop_front();
            }
            if test {
                if let Some(i) = s.announced.iter().position(|(a, _)| *a == p) {
                    // Presses arrive in order: the ones before it were lost.
                    s.announced.drain(..=i);
                    return;
                }
            }
            let e = match p {
                Press::Key(_) if escape => Event::Escape,
                Press::Key(_) => Event::Key,
                Press::Button(4..=7) => Event::Scroll,
                Press::Button(_) => Event::Click,
            };
            s.last = Some(at);
            s.pending.get_or_insert(e);
            if e == Event::Escape {
                if s.esc.is_some_and(|t| at.saturating_duration_since(t) < ESC_TWICE) {
                    s.stop = true;
                }
                s.esc = Some(at);
            }
        });
    }

    /// The listening thread runs from here on.
    pub fn started(&self) {
        self.with(|s| s.alive = true);
    }

    /// The listening thread has ended: Esc twice can't be seen any more, so everything stops.
    pub fn lost(&self) {
        self.with(|s| {
            s.alive = false;
            s.stop = true;
        });
    }

    pub fn is_alive(&self) -> bool {
        self.with(|s| s.alive)
    }

    pub fn stop_requested(&self) -> bool {
        self.with(|s| s.stop)
    }

    /// The first thing the user did since the last look; forgets it.
    pub fn take(&self) -> Option<Event> {
        self.with(|s| s.pending.take())
    }

    /// Did the user do something after `t`?
    pub fn since(&self, t: Instant) -> bool {
        self.with(|s| s.last.is_some_and(|l| l > t))
    }

    pub fn quiet_for(&self) -> Duration {
        self.with(|s| s.last.map_or(Duration::MAX, |t| t.elapsed()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ms(n: u64) -> Duration {
        Duration::from_millis(n)
    }

    #[test]
    fn esc_twice_stops_and_slow_presses_do_not() {
        let (w, t) = (Watch::default(), Instant::now());
        w.saw(Press::Button(1), false, false, t);
        w.saw(Press::Key(9), true, false, t + ms(10));
        assert!(!w.stop_requested());
        w.saw(Press::Key(9), true, false, t + ms(500));
        assert!(w.stop_requested());
        assert_eq!(w.take(), Some(Event::Click), "the first thing they did");
        assert_eq!(w.take(), None);
        let w = Watch::default();
        w.saw(Press::Key(9), true, false, t);
        w.saw(Press::Key(9), true, false, t + ms(2000));
        assert!(!w.stop_requested());
    }

    #[test]
    fn only_the_announced_presses_are_her_own() {
        let (w, t) = (Watch::default(), Instant::now());
        for k in [10, 11, 10] {
            w.announce(Press::Key(k), t);
        }
        for k in [10, 11, 10] {
            w.saw(Press::Key(k), false, true, t + ms(1));
        }
        assert_eq!(w.take(), None);
        w.saw(Press::Key(10), false, true, t + ms(2));
        assert_eq!(w.take(), Some(Event::Key), "one more than she announced: a remote user");
        w.announce(Press::Key(10), t + ms(3));
        w.saw(Press::Key(10), false, false, t + ms(4));
        assert_eq!(w.take(), Some(Event::Key), "a real keyboard is never hers");
    }

    #[test]
    fn her_own_escape_does_not_stop_her_and_theirs_over_remote_control_does() {
        let (w, t) = (Watch::default(), Instant::now());
        for _ in 0..2 {
            w.announce(Press::Key(9), t);
            w.saw(Press::Key(9), true, true, t);
        }
        assert!(!w.stop_requested());
        w.saw(Press::Key(9), true, true, t + ms(100));
        w.saw(Press::Key(9), true, true, t + ms(300));
        assert!(w.stop_requested());
    }

    #[test]
    fn old_announcements_do_not_cover_later_presses() {
        let (w, t) = (Watch::default(), Instant::now());
        w.announce(Press::Button(1), t);
        w.saw(Press::Button(1), false, true, t + ms(3000));
        assert_eq!(w.take(), Some(Event::Click));
        w.saw(Press::Button(5), false, false, t + ms(3001));
        assert_eq!(w.take(), Some(Event::Scroll));
        assert!(w.since(t) && !w.since(t + ms(4000)));
    }

    #[test]
    fn losing_the_listener_stops_everything() {
        let w = Watch::default();
        assert!(!w.is_alive());
        w.started();
        assert!(w.is_alive() && !w.stop_requested());
        w.lost();
        assert!(!w.is_alive() && w.stop_requested());
        assert!(is_test_device("Virtual core XTEST keyboard") && !is_test_device("AT Translated Set 2 keyboard"));
    }
}
