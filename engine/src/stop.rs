//! Stop at any time: press Esc twice within a second. Checked between steps and before every action.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

/// Shared flags between the watcher thread and the agent.
#[derive(Clone, Default)]
pub struct StopSignal {
    stopped: Arc<AtomicBool>,
    /// True while the agent itself is sending input, so its own Esc key presses don't count.
    acting: Arc<AtomicBool>,
}

impl StopSignal {
    pub fn is_stopped(&self) -> bool {
        self.stopped.load(Ordering::SeqCst)
    }

    pub fn stop(&self) {
        self.stopped.store(true, Ordering::SeqCst);
    }

    pub fn set_acting(&self, on: bool) {
        self.acting.store(on, Ordering::SeqCst);
    }

    /// Start the background watcher (Windows only; elsewhere it does nothing).
    pub fn watch_escape(&self) {
        #[cfg(windows)]
        {
            use windows::Win32::UI::Input::KeyboardAndMouse::{GetAsyncKeyState, VK_ESCAPE};
            let me = self.clone();
            // Low-level hooks see only the user's own keys (not the agent's), so they're the first choice.
            if crate::hooks::start() {
                std::thread::spawn(move || {
                    while !me.is_stopped() {
                        std::thread::sleep(Duration::from_millis(30));
                        if crate::hooks::stop_requested() {
                            me.stop();
                            eprintln!("\n  Esc pressed twice: stopping.");
                        }
                    }
                });
                return;
            }
            std::thread::spawn(move || {
                let mut was_down = false;
                let mut last_press: Option<Instant> = None;
                while !me.is_stopped() {
                    std::thread::sleep(Duration::from_millis(30));
                    let down = unsafe { GetAsyncKeyState(VK_ESCAPE.0 as i32) } as u16 & 0x8000 != 0;
                    let pressed = down && !was_down;
                    was_down = down;
                    if !pressed || me.acting.load(Ordering::SeqCst) {
                        continue;
                    }
                    let now = Instant::now();
                    if last_press
                        .is_some_and(|t| now.duration_since(t) < Duration::from_millis(1200))
                    {
                        me.stop();
                        eprintln!("\n  Esc pressed twice: stopping.");
                        break;
                    }
                    last_press = Some(now);
                }
            });
        }
    }
}
