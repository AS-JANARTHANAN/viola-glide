//! Windows-only capabilities. Each task gets an exclusive, OS-released session lock.
use crate::{brain::Route, gates, win};
use std::{fs, io, os::windows::fs::OpenOptionsExt, path::PathBuf};
use windows::Win32::{
    Foundation::HWND,
    Graphics::Gdi::*,
    UI::{Input::KeyboardAndMouse::*, WindowsAndMessaging::*},
};

pub fn lock() -> Result<fs::File, String> {
    let dir = std::env::temp_dir().join("Viola");
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .share_mode(0)
        .open(dir.join("desktop.lock"))
        .map_err(|e| {
            if e.raw_os_error() == Some(32) {
                "Viola is already working on another task.".into()
            } else {
                e.to_string()
            }
        })
}
pub fn eligible(h: HWND) -> bool {
    let exe = win::exe_of(h);
    !exe.is_empty() && !win::is_shell(h) && gates::verdict(&exe, &win::title_of(h)).is_allowed()
}
fn frame(exe: &str) -> Result<HWND, String> {
    win::windows_of(exe)
        .into_iter()
        .find(|&h| {
            win::exe_of(h) == exe
                && !gates::is_private_title(&win::title_of(h))
                && (eligible(h) || exe == "code.exe")
        })
        .ok_or_else(|| format!("Open a regular {exe} window first."))
}

fn place(h: HWND, area: windows::Win32::Foundation::RECT, side: &str) -> Result<(), String> {
    let x = (area.left + area.right) / 2;
    let y = (area.top + area.bottom) / 2;
    let (left, right) = if side.ends_with("left") {
        (area.left, x)
    } else {
        (x, area.right)
    };
    let (top, bottom) = if side.starts_with("top") {
        (area.top, y)
    } else if side.starts_with("bottom") {
        (y, area.bottom)
    } else {
        (area.top, area.bottom)
    };
    unsafe {
        if IsZoomed(h).as_bool() || win::is_minimized(h) {
            let _ = ShowWindow(h, SW_RESTORE);
        }
        SetWindowPos(
            h,
            Some(HWND_TOP),
            left,
            top,
            right - left,
            bottom - top,
            SWP_NOACTIVATE | SWP_NOOWNERZORDER,
        )
        .map_err(|e| e.to_string())
    }
}

#[derive(serde::Deserialize)]
struct Project {
    name: String,
    path: PathBuf,
}
fn project(name: &str, recent: Option<HWND>) -> Result<String, String> {
    let path = std::env::var_os("VIOLA_PROJECTS")
        .map(PathBuf::from)
        .or_else(|| {
            std::env::var_os("USERPROFILE").map(|p| {
                PathBuf::from(p).join(r".gemini\antigravity\scratch\viola\agent\projects.json")
            })
        })
        .ok_or("No project index configured.")?;
    let list: Vec<Project> = serde_json::from_reader(io::BufReader::new(
        fs::File::open(path).map_err(|_| "Set VIOLA_PROJECTS to your projects.json file.")?,
    ))
    .map_err(|_| "Invalid project index.")?;
    let target = if name == "this" {
        let h = recent
            .filter(|&h| eligible(h) && win::exe_of(h) == "explorer.exe")
            .ok_or("Select a project folder in Explorer first.")?;
        win::title_of(h).to_lowercase()
    } else {
        name.to_string()
    };
    let mut matches = list
        .iter()
        .filter(|p| !target.is_empty() && p.name.to_lowercase() == target);
    let p = matches
        .next()
        .ok_or("No exact match in the project index.")?;
    if matches.next().is_some() {
        return Err("Ambiguous project name.".into());
    }
    let s = p.path.to_str().ok_or("Invalid folder name.")?;
    if !p.path.is_absolute() || s.starts_with(['\\', '/']) || !p.path.is_dir() {
        return Err("The indexed folder must be a local directory.".into());
    }
    gates::check_path(s)?;
    win::shell_open(s)?;
    Ok(format!("Opened {} in Explorer.", p.name))
}

pub fn execute(route: Route, recent: Option<HWND>) -> Result<String, String> {
    match route {
        Route::Launch(exe) => {
            win::shell_open(exe)?;
            Ok(format!("Launch requested for {exe}."))
        }
        Route::Web(url) => {
            gates::check_url(&url)?;
            win::shell_open(&url)?;
            Ok("Link sent to the default browser.".into())
        }
        Route::Project(name) => project(&name, recent),
        Route::Check => Ok(crate::doctor::run().to_string()),
        Route::Switch(exe) => {
            if win::force_front(frame(&exe)?) {
                Ok(format!("Switched to {exe}."))
            } else {
                Err("Windows could not focus that app.".into())
            }
        }
        Route::Media(vk) => {
            if !(0xad..=0xb1).contains(&vk) && vk != 0xb3 {
                return Err("Invalid media control.".into());
            }
            unsafe {
                keybd_event(vk, 0, KEYBD_EVENT_FLAGS(0), 0);
                keybd_event(vk, 0, KEYEVENTF_KEYUP, 0);
            }
            Ok("Media key sent.".into())
        }
        Route::Tile(app, side, other) => {
            win::init_dpi();
            let first = frame(&app)?;
            let second = if other.is_empty() {
                None
            } else {
                Some(frame(&other)?)
            };
            let mut info = MONITORINFO {
                cbSize: std::mem::size_of::<MONITORINFO>() as u32,
                ..Default::default()
            };
            unsafe {
                GetMonitorInfoW(
                    MonitorFromWindow(first, MONITOR_DEFAULTTONEAREST),
                    &mut info,
                )
                .ok()
                .map_err(|e| e.to_string())?;
            }
            place(first, info.rcWork, &side)?;
            if let Some(h) = second {
                place(h, info.rcWork, "right")?;
            }
            Ok("Window layout applied.".into())
        }
        Route::Recall => {
            let h = recent
                .filter(|&h| eligible(h))
                .ok_or("No previous window is available.")?;
            if win::force_front(h) {
                Ok("Returned to the previous window.".into())
            } else {
                Err("Unable to restore this window.".into())
            }
        }
        Route::Task => Err("This needs the task planner.".into()),
    }
}

// WinEvent callbacks only send timing signals. No control values or text are captured.
mod settle {
    use std::{
        cell::RefCell,
        sync::{
            mpsc::{sync_channel, Receiver, SyncSender},
            OnceLock,
        },
        time::{Duration, Instant},
    };
    use windows::Win32::{
        Foundation::HWND,
        UI::{Accessibility::*, WindowsAndMessaging::*},
    };
    thread_local! {static TX:RefCell<Option<SyncSender<Instant>>>=const{RefCell::new(None)};}
    unsafe extern "system" fn changed(
        _: HWINEVENTHOOK,
        _: u32,
        _: HWND,
        _: i32,
        _: i32,
        _: u32,
        _: u32,
    ) {
        TX.with(|slot| {
            if let Some(tx) = slot.borrow().as_ref() {
                let _ = tx.try_send(Instant::now());
            }
        });
    }
    pub fn listen(pid: u32) -> Option<Receiver<Instant>> {
        static INIT: OnceLock<u32> = OnceLock::new();
        if pid == 0 || *INIT.get_or_init(|| pid) != pid {
            return None;
        }
        let (tx, rx) = sync_channel(128);
        std::thread::spawn(move || unsafe {
            TX.with(|slot| *slot.borrow_mut() = Some(tx));
            let hook = SetWinEventHook(
                EVENT_OBJECT_CREATE,
                EVENT_OBJECT_VALUECHANGE,
                None,
                Some(changed),
                pid,
                0,
                WINEVENT_OUTOFCONTEXT,
            );
            if hook.is_invalid() {
                return;
            }
            let mut msg = MSG::default();
            while GetMessageW(&mut msg, None, 0, 0).0 > 0 {}
        });
        Some(rx)
    }
    pub fn wait(rx: &Receiver<Instant>, start: Instant, cap: Duration, typing: bool) {
        let deadline = start + cap;
        let mut end = if typing {
            (start + Duration::from_millis(125)).min(deadline)
        } else {
            deadline
        };
        while Instant::now() < end {
            match rx.recv_timeout(end.saturating_duration_since(Instant::now())) {
                Ok(t) if t >= start => {
                    end = (t + Duration::from_millis(if typing { 80 } else { 140 })).min(deadline)
                }
                Ok(_) => {}
                Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => {
                    std::thread::sleep(deadline.saturating_duration_since(Instant::now()));
                    break;
                }
                Err(_) => break,
            }
        }
    }
}
pub use settle::{listen, wait};
#[cfg(test)]
mod tests {
    #[test]
    fn refuses_unknown_desktop_options() {
        assert!(
            serde_json::from_str::<super::Request>(r#"{"goal":"hello","provider":"custom"}"#)
                .is_err()
        );
        let r: super::Request = serde_json::from_str(r#"{"goal":"hello"}"#).unwrap();
        assert!(r.target().is_err());
    }
    #[test]
    fn timing_falls_back_if_hook_disappears() {
        use std::time::{Duration, Instant};
        let (tx, rx) = std::sync::mpsc::channel();
        drop(tx);
        let start = Instant::now();
        super::wait(&rx, start, Duration::from_millis(8), true);
        assert!(start.elapsed() >= Duration::from_millis(8));
    }
}

fn describe(h: HWND) -> serde_json::Value {
    let exe = win::exe_of(h);
    if exe.is_empty() || gates::OFF_LIMITS.contains(&exe.as_str()) || win::is_shell(h) {
        return serde_json::Value::Null;
    }
    let title = win::title_of(h);
    if title.is_empty() || !gates::verdict(&exe, &title).is_allowed() {
        return serde_json::Value::Null;
    }
    let mut pid = 0;
    unsafe {
        GetWindowThreadProcessId(h, Some(&mut pid));
    }
    serde_json::json!({"id":h.0 as isize,"pid":pid,"app":exe,"title":title.chars().take(104).collect::<String>()})
}
pub fn targets() {
    println!(
        "{}",
        serde_json::Value::Array(
            win::real_windows()
                .into_iter()
                .map(describe)
                .filter(|v| !v.is_null())
                .collect()
        )
    );
}
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub goal: String,
    #[serde(default)]
    pub id: isize,
    #[serde(default)]
    pub pid: u32,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub voice: bool,
    #[serde(default)]
    pub background: bool,
    #[serde(default)]
    pub model: String,
    #[serde(default)]
    pub previous: Option<WindowRef>,
}
#[derive(serde::Deserialize)]
pub struct WindowRef {
    pub id: isize,
    pub pid: u32,
    pub title: String,
}
impl Request {
    pub fn target(&self) -> Result<HWND, String> {
        WindowRef {
            id: self.id,
            pid: self.pid,
            title: self.title.clone(),
        }
        .target()
    }
}
impl WindowRef {
    pub fn target(&self) -> Result<HWND, String> {
        let h = HWND(self.id as *mut _);
        let info = describe(h);
        if self.id == 0
            || !win::is_window(h)
            || info.is_null()
            || info["pid"] != self.pid
            || info["title"] != self.title
        {
            return Err("Choose an open window in the target menu. The last window is unavailable or changed.".into());
        }
        Ok(h)
    }
}
