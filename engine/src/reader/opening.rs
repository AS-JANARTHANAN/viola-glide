//! Windows, apps, web pages and folders.
use super::*;

impl WinDesktop {
    pub(super) fn window(&mut self, what: WindowOp, app: &str) -> Result<(), String> {
        if what == WindowOp::ShowDesktop {
            return Keyboard::new()
                .send_keys("{Win}d")
                .map_err(|e| format!("show desktop failed: {e}"));
        }
        let hs: Vec<HWND> = if app.trim().is_empty() {
            vec![if win::is_window(self.target) {
                self.target
            } else {
                win::foreground()
            }]
        } else {
            win::windows_of(app)
        };
        let Some(&h) = hs.first() else {
            return Err(format!("No open window matches '{app}'."));
        };
        match what {
            WindowOp::Minimize => {
                hs.iter().for_each(|&w| win::minimize(w));
                return Ok(());
            }
            WindowOp::Maximize => win::maximize(h),
            WindowOp::Front | WindowOp::ShowDesktop => {}
        }
        if gates::verdict(&win::exe_of(h), &win::title_of(h)).is_allowed() {
            self.target = h;
        }
        win::force_front(h);
        Ok(())
    }

    pub(super) fn open_app(&mut self, app: &str) -> Result<(), String> {
        let exe = gates::app_exe(app)?;
        let before: Vec<HWND> = win::windows_of(exe);
        win::shell_open(exe).map_err(|e| format!("Couldn't start {app}: {e}"))?;
        let start = Instant::now();
        while start.elapsed() < Duration::from_secs(10) {
            std::thread::sleep(Duration::from_millis(250));
            let now = win::windows_of(exe);
            // Store apps (Calculator) live in ApplicationFrameHost: fall back to the newest window in front.
            let fresh = now
                .iter()
                .copied()
                .find(|h| !before.contains(h))
                .or_else(|| {
                    (start.elapsed() > Duration::from_secs(3))
                        .then(win::foreground)
                        .filter(|&h| !Self::is_thief(h))
                });
            if let Some(h) = fresh {
                self.target = h;
                win::force_front(h);
                return Ok(());
            }
        }
        Err(format!("{app} started but no window appeared yet."))
    }

    pub(super) fn open_url(&mut self, url: &str) -> Result<(), String> {
        gates::check_url(url)?;
        // A blank new tab in front (the model pressed Ctrl+T first): go there in it instead of leaving it empty
        // and opening yet another tab.
        let fg = win::foreground();
        let title = win::title_of(fg).to_lowercase();
        if crate::instant::is_browser(&win::exe_of(fg))
            && (title.starts_with("new tab") || title.starts_with("untitled"))
            && fg == self.target
        {
            let keys = Keyboard::new();
            if keys.send_keys("{Ctrl}l").is_ok() {
                std::thread::sleep(Duration::from_millis(150));
                if keys.send_text(url.trim()).is_ok() && keys.send_keys("{Enter}").is_ok() {
                    return Ok(());
                }
            }
        }
        win::shell_open(url.trim())?;
        if let Some(h) = win::wait_for_browser(4000) {
            self.target = h;
            win::force_front(h);
        }
        Ok(())
    }

    pub(super) fn open_path(&mut self, path: &str) -> Result<(), String> {
        let home = std::env::var("USERPROFILE").unwrap_or_default();
        let mut p = path.trim().replace("%USERPROFILE%", &home);
        if let Some(rest) = p.strip_prefix('~') {
            p = format!("{home}{rest}");
        }
        gates::check_path(&p)?;
        let meta = std::fs::metadata(&p).map_err(|_| format!("Not found: {p}"))?;
        if meta.is_file() {
            gates::check_path(&p)?;
        }
        win::shell_open(&p)
    }
}
